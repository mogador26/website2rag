"""Fixtures : index temporaire, faux encodeur lexical, faux reranker (aucun modèle à télécharger)."""
import hashlib
import os
import sys

import numpy as np
import pytest

import common
import index

DIM = 256


def fake_embed(texts, kind="doc"):
    """Sac de mots haché : la similarité cosinus reflète le recouvrement lexical."""
    out = []
    for t in texts:
        v = np.zeros(DIM)
        for tok in common.tokenize(t):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % DIM] += 1
        n = np.linalg.norm(v)
        if n == 0:
            v[0], n = 1.0, 1.0
        out.append((v / n).tolist())
    return out


class FakeReranker:
    """Score entre 0 et 1 = part des mots de la question présents dans l'extrait."""
    def predict(self, pairs):
        scores = []
        for q, d in pairs:
            qt, dt = set(common.tokenize(q)), set(common.tokenize(d))
            scores.append(len(qt & dt) / len(qt) if qt else 0.0)
        return scores


@pytest.fixture
def rag(tmp_path, monkeypatch):
    """Environnement isolé : base temporaire, encodeur et reranker factices."""
    db = tmp_path / "db"
    monkeypatch.setattr(common, "DB_DIR", db)
    monkeypatch.setattr(index, "DB_DIR", db)
    monkeypatch.setattr(common, "embed", fake_embed)
    monkeypatch.setattr(index, "embed", fake_embed)
    monkeypatch.setattr(common, "_reranker", FakeReranker())
    common._bm25_cache.clear()
    monkeypatch.setattr(common, "EMBED_MODEL", "test/model")
    for var in ("RAG_QUERY_PREFIX", "RAG_DOC_PREFIX"):
        monkeypatch.delenv(var, raising=False)
    return db


def run_index(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["index.py", *map(str, args)])
    return index.main()


def write_site(root):
    """Mini-site : 2 pages HTML, 1 PDF valide, 1 .md avec en-tête, 1 .txt Windows-1252."""
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text(
        "<html><head><title>Accueil</title></head><body><nav>menu</nav><main><h1>Bienvenue</h1>"
        "<p>Texte de la page accueil de l'association avec assez de contenu pour passer.</p></main></body></html>",
        encoding="utf-8")
    (root / "docs" / "tarifs.html").write_text(
        "<html><head><title>Tarifs</title></head><body><main><h1>Tarifs</h1>"
        "<p>Les adhérents règlent une cotisation annuelle de 120 euros avant le 31 janvier.</p></main></body></html>",
        encoding="utf-8")
    (root / "notes.md").write_text(
        "---\ntitle: Guide des adhésions\nlayout: page\n---\n## Conditions\n\n"
        "Pour adhérer il faut remplir le formulaire papier et fournir un justificatif.\n", encoding="utf-8")
    (root / "plain.txt").write_bytes(
        "# ceci n'est pas un titre\nLe règlement intérieur précise les horaires d'ouverture du local.".encode("cp1252"))
    import pymupdf
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "Rapport annuel de la trésorerie : le budget 2025 est équilibré.", fontsize=11)
    d.save(root / "docs" / "rapport.pdf")
