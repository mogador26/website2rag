"""Briques communes : embeddings, base vectorielle, recherche hybride, garde-fous de l'index."""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

try:  # charge la configuration LLM (clé API, modèle...) depuis un fichier .env s'il existe
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DB_DIR = Path(os.environ.get("RAG_DB", "db"))
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "BAAI/bge-m3")
RERANK_MODEL = os.environ.get("RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")

# Langue du lemmatiseur BM25 ("french" par défaut ; "" ou "none" pour le désactiver)
STEM_LANG = os.environ.get("RAG_STEM_LANG", "french").strip().lower()
if STEM_LANG in ("", "none", "non", "0"):
    STEM_LANG = ""


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        sys.exit(f"{name} doit être un nombre (reçu : {os.environ[name]!r})")


# Refus de répondre : points de départ prudents, à calibrer avec `eval.py` (voir README)
MIN_SIM = _env_float("RAG_MIN_SIM", 0.30)         # similarité cosinus du meilleur extrait (sans reranker)
MIN_RERANK = _env_float("RAG_MIN_RERANK", 0.01)   # score du reranker, entre 0 et 1 (avec reranker)
MAX_PER_SOURCE = int(_env_float("RAG_MAX_PER_SOURCE", 3))   # 0 = pas de plafond

_embedder = None
_reranker = None
_bm25_cache = {}
_clients = {}
_legacy_warned = False


# ------------------------------------------------------------ Embeddings -----
def _auto_prefixes(model):
    """Les modèles e5 exigent 'query: ' / 'passage: ' ; bge-m3 n'en demande pas."""
    if re.search(r"(^|[/_-])e5([/_-]|$)", model.lower()):
        return "query: ", "passage: "
    return "", ""


def prefixes():
    """(préfixe des requêtes, préfixe des documents), surchargeables par RAG_QUERY_PREFIX / RAG_DOC_PREFIX."""
    q, d = _auto_prefixes(EMBED_MODEL)
    return os.environ.get("RAG_QUERY_PREFIX", q), os.environ.get("RAG_DOC_PREFIX", d)


def embed(texts, kind="doc"):
    """Vecteurs normalisés. kind = "doc" (indexation) ou "query" (question) : préfixe adapté au modèle."""
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL)
    query_prefix, doc_prefix = prefixes()
    prefix = query_prefix if kind == "query" else doc_prefix
    texts = [prefix + t for t in texts] if prefix else list(texts)
    return _embedder.encode(texts, normalize_embeddings=True, batch_size=16).tolist()


# --------------------------------------------------------------- Chroma -----
def collection():
    import chromadb
    key = str(DB_DIR)
    if key not in _clients:
        _clients[key] = chromadb.PersistentClient(key)
    return _clients[key].get_or_create_collection("site", metadata={"hnsw:space": "cosine"})


def _meta_path():
    return DB_DIR / "index_meta.json"


def _signature():
    return {"embed_model": EMBED_MODEL, "doc_prefix": prefixes()[1]}


def check_index(col, writing=False, full=False):
    """Garde-fou : refuse de mélanger deux modèles d'embeddings (ou deux préfixes) dans un même index.

    - index créé avant l'existence de ce garde-fou : on suppose le modèle courant (avertissement) ;
    - lecture (writing=False) avec un modèle différent : arrêt explicite ;
    - écriture avec un modèle différent : arrêt, sauf avec --full qui reconstruit tout.
    """
    global _legacy_warned
    sig = _signature()
    path = _meta_path()
    stored = None
    if path.exists():
        try:
            stored = json.loads(path.read_text())
        except (OSError, ValueError):
            print("Attention : index_meta.json illisible ; il sera réécrit.", file=sys.stderr)

    if stored is None:
        if col.count() > 0 and not full and not _legacy_warned:
            _legacy_warned = True
            print(f"Attention : cet index n'enregistre pas son modèle d'embeddings ; on suppose "
                  f"« {sig['embed_model']} ». Relancez index.py --full si vous l'avez changé.", file=sys.stderr)
    elif (stored.get("embed_model"), stored.get("doc_prefix", "")) != (sig["embed_model"], sig["doc_prefix"]):
        if not (writing and full):
            sys.exit(
                "Modèle d'embeddings incompatible avec l'index existant.\n"
                f"  index créé avec : {stored.get('embed_model')!r} (préfixe documents {stored.get('doc_prefix', '')!r})\n"
                f"  configuration   : {sig['embed_model']!r} (préfixe documents {sig['doc_prefix']!r})\n"
                "Rétablissez RAG_EMBED_MODEL / RAG_DOC_PREFIX, ou reconstruisez l'index : index.py <dossier> --full")

    if writing:
        _meta_path().parent.mkdir(parents=True, exist_ok=True)
        _meta_path().write_text(json.dumps(
            {**sig, "query_prefix": prefixes()[0]}, ensure_ascii=False, indent=1))


# ------------------------------------------------------- BM25 / français -----
_STOPWORDS_FR = set("""
a au aux avec ce ces cet cette c d dans de des du elle elles en es est et il ils j je l la le les leur leurs
m ma mais me mes mon n ne nos notre nous on ou où par pas pour qu que qui s sa se ses si son sont sur t ta te
tes toi ton tu un une vos votre vous y à été être ont ai as avons avez
""".split())
_stemmer = None
_stemmer_loaded = False


def _get_stemmer():
    global _stemmer, _stemmer_loaded
    if not _stemmer_loaded:
        _stemmer_loaded = True
        _stemmer = None
        if STEM_LANG:
            try:
                import snowballstemmer
                _stemmer = snowballstemmer.stemmer(STEM_LANG).stemWord
            except Exception:   # paquet absent ou langue inconnue : on retombe sur les mots entiers
                print("Attention : snowballstemmer indisponible, BM25 sans lemmatisation "
                      "(pip install snowballstemmer).", file=sys.stderr)
    return _stemmer


def _strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def tokenize(text):
    """Mots en minuscules, sans mots vides français, lemmatisés (Snowball), sans accents."""
    stem = _get_stemmer()
    out = []
    for tok in re.findall(r"\w+", text.lower()):
        if STEM_LANG == "french" and tok in _STOPWORDS_FR:
            continue
        if len(tok) < 2 and not tok.isdigit():
            continue
        out.append(_strip_accents(stem(tok) if stem else tok))
    return out


def _bm25(col):
    from rank_bm25 import BM25Okapi
    n = col.count()
    if _bm25_cache.get("n") != n or _bm25_cache.get("db") != str(DB_DIR):
        data = col.get(include=["documents", "metadatas"])
        _bm25_cache.update(
            n=n, db=str(DB_DIR), ids=data["ids"], docs=data["documents"], metas=data["metadatas"],
            index=BM25Okapi([tokenize(d) or ["_"] for d in data["documents"]]),
        )
    return _bm25_cache


# ----------------------------------------------- Dédoublonnage / diversité -----
def _body(text):
    """Texte d'un chunk sans sa première ligne de contexte (titre > section)."""
    head, sep, rest = text.partition("\n\n")
    return rest if sep else text


def dedupe(hits, threshold=0.9):
    """Retire les extraits identiques ou quasi identiques (Jaccard des mots >= seuil) ; garde le mieux classé."""
    kept, sigs = [], []
    for h in hits:
        sig = frozenset(tokenize(_body(h["text"])))
        if sig and any(s and len(sig & s) / len(sig | s) >= threshold for s in sigs):
            continue
        kept.append(h)
        sigs.append(sig)
    return kept


def diversify(hits, k, max_per_source):
    """Au plus `max_per_source` extraits par source ; si cela laisse moins de k résultats, on complète avec les écartés."""
    if not max_per_source or max_per_source <= 0:
        return hits[:k]
    out, overflow, count = [], [], {}
    for h in hits:
        src = h["meta"].get("source")
        if count.get(src, 0) < max_per_source:
            out.append(h)
            count[src] = count.get(src, 0) + 1
            if len(out) == k:
                return out
        else:
            overflow.append(h)
    return out + overflow[:k - len(out)]


# ------------------------------------------------------------- Recherche -----
def should_abstain(res, min_sim=None, min_rerank=None):
    """Faut-il refuser de répondre ? Renvoie (bool, raison). Pas de signal (BM25 seul) : on ne refuse pas."""
    min_sim = MIN_SIM if min_sim is None else min_sim
    min_rerank = MIN_RERANK if min_rerank is None else min_rerank
    if res.get("best_rerank") is not None:
        s = res["best_rerank"]
        return s < min_rerank, f"score du reranker {s:.3f} (seuil {min_rerank})"
    if res.get("best_sim") is not None:
        s = res["best_sim"]
        return s < min_sim, f"similarité {s:.3f} (seuil {min_sim})"
    return False, "aucun signal de pertinence"


def retrieve(query, k=6, rerank=False, pool=30, mode="hybrid", max_per_source=None):
    """Recherche complète. mode = "hybrid" (vecteurs + BM25, fusion RRF), "vector" ou "bm25".

    Renvoie {"hits": [...], "best_sim": similarité cosinus du meilleur voisin vectoriel (ou None),
             "best_rerank": meilleur score du reranker (ou None)}.
    Chaque hit : {"id", "text", "meta", "sim" (ou None), "rerank" (si reranké)}.
    """
    if mode not in ("hybrid", "vector", "bm25"):
        raise ValueError(f"mode inconnu : {mode!r}")
    max_per_source = MAX_PER_SOURCE if max_per_source is None else max_per_source
    col = collection()
    check_index(col)
    n = col.count()
    if n == 0:
        raise SystemExit("Index vide : lancez d'abord index.py")

    items, scores, best_sim = {}, {}, None
    if mode in ("hybrid", "vector"):
        vec = col.query(query_embeddings=[embed([query], kind="query")[0]], n_results=min(pool, n),
                        include=["documents", "metadatas", "distances"])
        for rank, (i, d, m, dist) in enumerate(zip(vec["ids"][0], vec["documents"][0],
                                                   vec["metadatas"][0], vec["distances"][0])):
            items[i] = {"id": i, "text": d, "meta": m, "sim": 1.0 - dist}
            scores[i] = scores.get(i, 0) + 1 / (60 + rank)
        best_sim = max((h["sim"] for h in items.values()), default=None)

    if mode in ("hybrid", "bm25"):
        bm = _bm25(col)
        raw = bm["index"].get_scores(tokenize(query) or ["_"])
        top = sorted(range(len(raw)), key=lambda j: raw[j], reverse=True)[:pool]
        for rank, j in enumerate(top):
            if raw[j] <= 0:
                break
            i = bm["ids"][j]
            items.setdefault(i, {"id": i, "text": bm["docs"][j], "meta": bm["metas"][j], "sim": None})
            scores[i] = scores.get(i, 0) + 1 / (60 + rank)

    ranked = dedupe([items[i] for i in sorted(scores, key=scores.get, reverse=True)])

    best_rerank = None
    if rerank and ranked:
        global _reranker
        if _reranker is None:
            from sentence_transformers import CrossEncoder
            _reranker = CrossEncoder(RERANK_MODEL)
        cand = ranked[:pool]
        for c, s in zip(cand, _reranker.predict([(query, c["text"]) for c in cand])):
            c["rerank"] = float(s)
        ranked = sorted(cand, key=lambda c: c["rerank"], reverse=True)
        best_rerank = ranked[0]["rerank"]

    return {"hits": diversify(ranked, k, max_per_source), "best_sim": best_sim, "best_rerank": best_rerank}


def search(query, k=6, rerank=False, pool=30, **kwargs):
    """Compatibilité : liste des extraits seulement (voir `retrieve` pour les scores)."""
    return retrieve(query, k=k, rerank=rerank, pool=pool, **kwargs)["hits"]
