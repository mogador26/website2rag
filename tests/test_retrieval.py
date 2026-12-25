"""Recherche : lemmatisation BM25, préfixes, dédoublonnage, diversité, refus, garde-fou de l'index."""
import json

import pytest

import common
from conftest import run_index, write_site


# ---------------------------------------------------------------- BM25 / français -----
def test_tokenize_lemmatise_et_retire_les_mots_vides():
    assert common.tokenize("adhérent") == common.tokenize("adhérents")
    assert common.tokenize("cotisation") == common.tokenize("cotisations")
    toks = common.tokenize("Quels sont les tarifs de l'adhésion ?")
    assert "les" not in toks and "de" not in toks and "sont" not in toks
    assert all(t == t.lower() and t.isascii() for t in toks)     # minuscules, sans accents


def test_tokenize_garde_les_nombres():
    assert "2025" in common.tokenize("budget 2025")
    assert "5" in common.tokenize("page 5")


def test_tokenize_sans_lemmatiseur(monkeypatch):
    monkeypatch.setattr(common, "STEM_LANG", "")
    monkeypatch.setattr(common, "_stemmer_loaded", False)
    monkeypatch.setattr(common, "_stemmer", None)      # restauré en fin de test
    assert common.tokenize("adhérent") != common.tokenize("adhérents")   # mots entiers : pas de rapprochement


# ------------------------------------------------------------------- Préfixes -----
def test_prefixes_e5_automatiques(monkeypatch):
    monkeypatch.setattr(common, "EMBED_MODEL", "intfloat/multilingual-e5-small")
    assert common.prefixes() == ("query: ", "passage: ")


def test_prefixes_bge_m3_aucun(monkeypatch):
    monkeypatch.setattr(common, "EMBED_MODEL", "BAAI/bge-m3")
    assert common.prefixes() == ("", "")


def test_prefixes_surcharge_par_variable(monkeypatch):
    monkeypatch.setattr(common, "EMBED_MODEL", "BAAI/bge-m3")
    monkeypatch.setenv("RAG_QUERY_PREFIX", "Q: ")
    monkeypatch.setenv("RAG_DOC_PREFIX", "")
    assert common.prefixes() == ("Q: ", "")


# --------------------------------------------------- Dédoublonnage et diversité -----
def hit(i, source, body, title="T"):
    return {"id": i, "text": f"{title}\n\n{body}", "meta": {"source": source}}


def test_dedupe_retire_les_doublons_et_garde_le_mieux_classe():
    hits = [hit("a", "p1", "La cotisation annuelle est de 120 euros", "Page 1"),
            hit("b", "p2", "La cotisation annuelle est de 120 euros", "Page 2"),   # même corps, autre titre
            hit("c", "p3", "Le local ouvre le samedi matin")]
    assert [h["id"] for h in common.dedupe(hits)] == ["a", "c"]


def test_dedupe_garde_les_textes_distincts():
    hits = [hit("a", "p1", "Contact par courriel"), hit("b", "p2", "Contact par téléphone")]
    assert len(common.dedupe(hits)) == 2


def test_diversify_plafonne_par_source():
    hits = [hit(f"a{i}", "A", f"texte {i}") for i in range(4)] + [hit("b0", "B", "autre"), hit("c0", "C", "encore")]
    ids = [h["id"] for h in common.diversify(hits, k=4, max_per_source=2)]
    assert ids == ["a0", "a1", "b0", "c0"]


def test_diversify_complete_si_pas_assez_de_sources():
    hits = [hit(f"a{i}", "A", f"texte {i}") for i in range(5)]
    assert len(common.diversify(hits, k=4, max_per_source=2)) == 4      # complété avec les écartés


def test_diversify_sans_plafond():
    hits = [hit(f"a{i}", "A", f"texte {i}") for i in range(5)]
    assert [h["id"] for h in common.diversify(hits, k=3, max_per_source=0)] == ["a0", "a1", "a2"]


# ------------------------------------------------------------ Refus de répondre -----
def test_should_abstain_avec_reranker():
    assert common.should_abstain({"best_rerank": 0.001, "best_sim": 0.9}, min_rerank=0.01)[0]
    assert not common.should_abstain({"best_rerank": 0.5, "best_sim": 0.1}, min_rerank=0.01)[0]


def test_should_abstain_sans_reranker():
    assert common.should_abstain({"best_rerank": None, "best_sim": 0.2}, min_sim=0.3)[0]
    assert not common.should_abstain({"best_rerank": None, "best_sim": 0.5}, min_sim=0.3)[0]


def test_should_abstain_sans_signal_ne_refuse_pas():
    assert common.should_abstain({"best_rerank": None, "best_sim": None})[0] is False


# --------------------------------------------------------- Garde-fou de l'index -----
class FakeCol:
    def __init__(self, n):
        self._n = n

    def count(self):
        return self._n


def test_garde_fou_enregistre_puis_refuse_un_autre_modele(rag, monkeypatch):
    common.check_index(FakeCol(0), writing=True)
    assert json.loads((rag / "index_meta.json").read_text())["embed_model"] == "test/model"
    monkeypatch.setattr(common, "EMBED_MODEL", "autre/modele")
    with pytest.raises(SystemExit) as e:
        common.check_index(FakeCol(10))                                  # lecture
    assert "incompatible" in str(e.value) and "--full" in str(e.value)
    with pytest.raises(SystemExit):
        common.check_index(FakeCol(10), writing=True)                    # écriture sans --full


def test_garde_fou_full_autorise_le_changement_de_modele(rag, monkeypatch):
    common.check_index(FakeCol(0), writing=True)
    monkeypatch.setattr(common, "EMBED_MODEL", "autre/modele")
    common.check_index(FakeCol(10), writing=True, full=True)
    assert json.loads((rag / "index_meta.json").read_text())["embed_model"] == "autre/modele"


def test_garde_fou_refuse_un_changement_de_prefixe(rag, monkeypatch):
    common.check_index(FakeCol(0), writing=True)
    monkeypatch.setenv("RAG_DOC_PREFIX", "passage: ")
    with pytest.raises(SystemExit):
        common.check_index(FakeCol(5))


def test_garde_fou_index_ancien_sans_enregistrement(rag, capsys):
    common.check_index(FakeCol(10))                                      # lecture : avertit, ne bloque pas
    assert "n'enregistre pas son modèle" in capsys.readouterr().err
    assert not (rag / "index_meta.json").exists()
    common.check_index(FakeCol(10), writing=True)                        # écriture : enregistre
    assert (rag / "index_meta.json").exists()


def test_garde_fou_fichier_meta_illisible(rag, capsys):
    rag.mkdir(parents=True)
    (rag / "index_meta.json").write_text("{pas du json")
    common.check_index(FakeCol(0), writing=True)
    assert "illisible" in capsys.readouterr().err
    assert json.loads((rag / "index_meta.json").read_text())["embed_model"] == "test/model"


# ------------------------------------------------------ Recherche de bout en bout -----
@pytest.fixture
def indexed(rag, tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    write_site(site)
    run_index(monkeypatch, site, "--base-url", "http://x", "--fast-pdf")
    return site


def urls(res):
    return [h["meta"]["url"] for h in res["hits"]]


def test_bm25_trouve_le_singulier_pour_un_pluriel(indexed):
    res = common.retrieve("cotisation d'un adhérent", mode="bm25")
    assert urls(res)[0] == "http://x/docs/tarifs.html"


def test_index_enregistre_le_modele(indexed, rag):
    assert json.loads((rag / "index_meta.json").read_text())["embed_model"] == "test/model"


def test_changer_de_modele_bloque_la_recherche(indexed, monkeypatch):
    monkeypatch.setattr(common, "EMBED_MODEL", "autre/modele")
    with pytest.raises(SystemExit):
        common.retrieve("cotisation")


def test_retrieve_expose_les_scores(indexed):
    res = common.retrieve("cotisation annuelle adhérents", rerank=True)
    assert res["best_sim"] is not None and 0 <= res["best_rerank"] <= 1
    assert all("rerank" in h for h in res["hits"])
    assert res["hits"][0]["rerank"] == res["best_rerank"]


def test_question_pertinente_vs_hors_sujet(indexed):
    bon = common.retrieve("cotisation annuelle des adhérents", mode="vector")
    mauvais = common.retrieve("recette de la ratatouille provençale", mode="vector")
    assert bon["best_sim"] > mauvais["best_sim"]
    assert not common.should_abstain(bon, min_sim=0.2)[0]
    assert common.should_abstain(mauvais, min_sim=0.2)[0]


def test_retrieve_mode_inconnu(indexed):
    with pytest.raises(ValueError):
        common.retrieve("x", mode="nimporte")


def test_search_reste_compatible(indexed):
    hits = common.search("cotisation annuelle", k=3)
    assert isinstance(hits, list) and hits and "meta" in hits[0]


def test_k_est_respecte_et_pas_de_doublon(indexed):
    res = common.retrieve("association", k=3)
    ids = [h["id"] for h in res["hits"]]
    assert len(ids) <= 3 and len(set(ids)) == len(ids)
