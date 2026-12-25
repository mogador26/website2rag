"""Indexation : formats .md/.txt, robustesse aux fichiers défaillants, exclusions."""
import os
import sys

import pytest

import common
from conftest import run_index, write_site


def sources():
    data = common.collection().get(include=["metadatas"])
    return {m["source"]: m["type"] for m in data["metadatas"]}


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "site"
    root.mkdir()
    write_site(root)
    return root


def test_formats_indexes(rag, site, monkeypatch):
    run_index(monkeypatch, site, "--base-url", "http://x", "--fast-pdf")
    assert sources() == {"index.html": "html", "docs/tarifs.html": "html", "notes.md": "md",
                         "plain.txt": "txt", "docs/rapport.pdf": "pdf"}


def test_markdown_retire_l_en_tete_et_prend_le_titre(rag, site, monkeypatch):
    run_index(monkeypatch, site, "--fast-pdf")
    d = common.collection().get(where={"source": "notes.md"}, include=["documents", "metadatas"])
    assert d["metadatas"][0]["title"] == "Guide des adhésions"
    assert "layout" not in d["documents"][0] and d["documents"][0].startswith("Guide des adhésions")


def test_txt_accents_windows_1252_et_diese_non_titre(rag, site, monkeypatch):
    run_index(monkeypatch, site, "--fast-pdf")
    doc = common.collection().get(where={"source": "plain.txt"}, include=["documents"])["documents"][0]
    assert "règlement intérieur" in doc and "# ceci n'est pas un titre" in doc


def test_fichier_absent_ou_corrompu_n_interrompt_pas(rag, site, monkeypatch, capsys):
    os.symlink("/nonexistent/absent.md", site / "docs" / "absent.md")       # lien cassé
    (site / "docs" / "corrompu.pdf").write_bytes(b"pas un pdf \x00\x01")
    run_index(monkeypatch, site, "--fast-pdf")
    out = capsys.readouterr().out
    assert "2 fichier(s) ignoré(s)" in out and "docs/absent.md" in out and "docs/corrompu.pdf" in out
    assert "index.html" in sources() and "docs/tarifs.html" in sources()


def test_fichier_deja_indexe_qui_devient_illisible_reste_dans_l_index(rag, site, monkeypatch):
    run_index(monkeypatch, site, "--fast-pdf")
    avant = common.collection().count()
    (site / "docs" / "rapport.pdf").write_bytes(b"corrompu")
    run_index(monkeypatch, site, "--fast-pdf")
    assert "docs/rapport.pdf" in sources() and common.collection().count() == avant


def test_relance_sans_changement_ne_retraite_rien(rag, site, monkeypatch, capsys):
    run_index(monkeypatch, site, "--fast-pdf")
    capsys.readouterr()
    run_index(monkeypatch, site, "--fast-pdf")
    assert "'chunks': 0" in capsys.readouterr().out


def test_dossiers_techniques_ignores(rag, site, monkeypatch):
    for d in ("node_modules/pkg", ".git", "venv"):
        (site / d).mkdir(parents=True)
        (site / d / "LICENSE.txt").write_text("licence à ignorer, texte assez long pour dépasser le seuil minimum.")
    (site / "venv" / "pyvenv.cfg").write_text("home = /usr")
    run_index(monkeypatch, site, "--fast-pdf")
    assert not any(s.startswith(("node_modules", ".git", "venv")) for s in sources())


def test_exclusions(rag, site, monkeypatch):
    run_index(monkeypatch, site, "--fast-pdf", "--no-pdf", "--no-md", "--no-txt", "--exclude", "docs/*", "--full")
    assert sources() == {"index.html": "html"}


def test_dossier_inexistant_avec_full_ne_vide_pas_l_index(rag, site, tmp_path, monkeypatch):
    run_index(monkeypatch, site, "--fast-pdf")
    avant = common.collection().count()
    with pytest.raises(SystemExit):
        run_index(monkeypatch, tmp_path / "nexiste-pas", "--full")
    assert common.collection().count() == avant


def test_manifeste_illisible_est_reconstruit(rag, site, monkeypatch, capsys):
    run_index(monkeypatch, site, "--fast-pdf")
    (rag / "manifest.json").write_text("{pas du json")
    run_index(monkeypatch, site, "--fast-pdf")
    assert "est illisible" in capsys.readouterr().out
    assert len(sources()) == 5
