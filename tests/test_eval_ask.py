"""Évaluation (métriques, calibrage, CLI) et refus de répondre dans ask.py."""
import sys

import pytest

import ask
import common
import eval as ev
from conftest import run_index, write_site


# ------------------------------------------------------------ Fonctions pures -----
def test_rank_of():
    assert ev.rank_of(["http://x/a", "http://x/docs/tarifs.html"], "tarifs") == 2
    assert ev.rank_of(["http://x/a"], "tarifs") == 0


def test_compute_metrics():
    m = ev.compute_metrics([1, 3, 0, 12])
    assert m["recall@1"] == 0.25 and m["recall@3"] == 0.5 and m["recall@10"] == 0.5
    assert m["mrr"] == pytest.approx((1 + 1 / 3 + 0 + 1 / 12) / 4)


def test_compute_metrics_vide():
    assert ev.compute_metrics([])["mrr"] == 0.0


def test_calibration_et_recommandation():
    rows = ev.calibration(in_scores=[0.6, 0.7, 0.8], out_scores=[0.2, 0.35, 0.65], grid=[0.3, 0.5, 0.7])
    assert rows[0] == (0.3, 0.0, pytest.approx(1 / 3))          # seuil 0.3 : aucun faux refus, 1 hors-sujet refusé
    assert rows[1][1:] == (0.0, pytest.approx(2 / 3))
    assert rows[2][1] == pytest.approx(1 / 3)                    # seuil 0.7 : 1 question pertinente (0.6) refusée à tort
    assert ev.recommend_threshold(rows) == 0.5


def test_recommend_threshold_aucun():
    assert ev.recommend_threshold([(0.3, 0.5, 0.5)]) is None


def test_load_cases_csv(tmp_path):
    f = tmp_path / "q.csv"
    f.write_text("question;attendu\nQuel tarif ?;tarifs\nRecette ?;HORS-SUJET\n", encoding="utf-8")
    assert ev.load_cases(str(f)) == [("Quel tarif ?", "tarifs", None), ("Recette ?", "HORS-SUJET", None)]


# ---------------------------------------------------------- Intégration (index) -----
@pytest.fixture
def indexed(rag, tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    write_site(site)
    run_index(monkeypatch, site, "--base-url", "http://x", "--fast-pdf")
    return site


def run_eval(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["eval.py", *map(str, args)])
    ev.main()


@pytest.fixture
def questions(tmp_path):
    f = tmp_path / "q.csv"
    f.write_text("question;attendu\n"
                 "Quelle est la cotisation annuelle des adhérents ?;docs/tarifs\n"
                 "Comment adhérer à l'association ?;notes.md\n"
                 "Quel est le budget de la trésorerie ?;rapport.pdf\n"
                 "recette de la ratatouille provençale;HORS-SUJET\n", encoding="utf-8")
    return f


def test_eval_compare_affiche_toutes_les_configurations(indexed, questions, monkeypatch, capsys):
    run_eval(monkeypatch, questions, "--compare", "--csv", questions.parent / "detail.csv")
    out = capsys.readouterr().out
    for name in ("vecteurs seuls", "mots-clés seuls", "hybride sans plafond", "hybride (défaut)", "hybride + reranker"):
        assert name in out
    assert "3 question(s) pertinente(s), 1 hors-sujet" in out
    assert "Calibrage du seuil" in out and "seuil le plus strict sans faux refus" in out
    rows = (questions.parent / "detail.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 + 5 * 4                                  # en-tête + 5 configurations x 4 questions


def test_eval_min_recall_echoue(indexed, tmp_path, monkeypatch, capsys):
    f = tmp_path / "q2.csv"
    f.write_text("question;attendu\nQuelle est la cotisation annuelle ?;page-qui-nexiste-pas\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        run_eval(monkeypatch, f, "--min-recall", "0.8")
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "Questions échouées" in out and "page-qui-nexiste-pas" in out and "ÉCHEC" in out


def test_eval_min_recall_reussit(indexed, questions, monkeypatch):
    run_eval(monkeypatch, questions, "--min-recall", "0.5")        # ne doit pas sortir en erreur


def test_eval_ecrit_les_rangs_dans_le_classeur(indexed, tmp_path, monkeypatch):
    from openpyxl import Workbook, load_workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Évaluation"
    ws["A5"], ws["B5"] = "Quelle est la cotisation annuelle des adhérents ?", "docs/tarifs"
    ws["A6"], ws["B6"] = "recette de la ratatouille provençale", "HORS-SUJET"
    ws["C6"] = 99                                                    # ancien rang à effacer
    src, out = tmp_path / "eval.xlsx", tmp_path / "res.xlsx"
    wb.save(src)
    run_eval(monkeypatch, src, "--out", out, "--k", "3")
    ws2 = load_workbook(out)["Évaluation"]
    assert ws2["C5"].value >= 1 and ws2["C6"].value is None and ws2["G2"].value == 3


# ------------------------------------------------------------------- ask.py -----
def test_ask_refuse_sans_appeler_le_llm(indexed, monkeypatch):
    def interdit(*a, **k):
        raise AssertionError("le LLM ne doit pas être appelé")
    monkeypatch.setattr(ask, "complete", interdit)
    text, sources, abstained = ask.answer("recette de la ratatouille provençale", min_sim=0.2)
    assert abstained and ask.NO_ANSWER in text and sources.startswith("[1] http")


def test_ask_appelle_le_llm_si_pertinent(indexed, monkeypatch):
    seen = {}
    monkeypatch.setattr(ask, "complete", lambda prompt, system=None, **k: seen.update(prompt=prompt) or "Réponse [1]")
    text, sources, abstained = ask.answer("cotisation annuelle des adhérents", min_sim=0.2)
    assert not abstained and text == "Réponse [1]"
    assert "http://x/docs/tarifs.html" in seen["prompt"]


def test_ask_debug_affiche_les_scores(indexed, monkeypatch):
    monkeypatch.setattr(ask, "complete", lambda *a, **k: "ok")
    _, sources, _ = ask.answer("cotisation annuelle", min_sim=0.0, rerank=True, debug=True)
    assert "(debug)" in sources and "sim=" in sources and "rerank=" in sources


def test_ask_rerank_utilise_le_seuil_du_reranker(indexed, monkeypatch):
    monkeypatch.setattr(ask, "complete", lambda *a, **k: "ok")
    _, _, abstained = ask.answer("recette de la ratatouille provençale", rerank=True, min_rerank=0.2)
    assert abstained
