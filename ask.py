"""Pose une question au RAG.

Usage :
    python ask.py "Quels sont les tarifs ?"
    python ask.py                      # mode interactif
    python ask.py "..." --rerank       # avec reranker (plus précis, plus lent)
    python ask.py "..." --debug        # affiche les scores (aide au calibrage des seuils)
Le LLM se configure via LLM_PROVIDER / LLM_MODEL / LLM_API_KEY (voir llm.py et .env.example).

Refus de répondre : si le meilleur extrait est sous le seuil de pertinence (RAG_MIN_SIM sans reranker,
RAG_MIN_RERANK avec), le LLM n'est pas appelé et les pages les plus proches sont proposées.
"""
import argparse

from common import retrieve, should_abstain
from llm import complete

SYSTEM = (
    "Tu es l'assistant documentaire d'un site web. Réponds en français, uniquement à partir "
    "des extraits fournis. Cite tes sources avec [n] après chaque affirmation. "
    "Si l'information n'est pas dans les extraits, dis-le clairement sans inventer."
)

NO_ANSWER = "Je n'ai trouvé aucune information pertinente sur le site pour répondre à cette question."


def answer(question, k=6, rerank=False, min_sim=None, min_rerank=None, max_per_source=None, debug=False):
    """Renvoie (texte, sources, refusé). Si la pertinence est trop faible, le LLM n'est pas appelé."""
    res = retrieve(question, k=k, rerank=rerank, max_per_source=max_per_source)
    hits = res["hits"]
    abstain, why = should_abstain(res, min_sim, min_rerank)
    sources = "\n".join(f"[{n}] {h['meta']['url']}" for n, h in enumerate(hits, 1))
    if debug:
        def fmt(n, h):
            sim = f"{h['sim']:.3f}" if h.get("sim") is not None else "-"
            rr = f" rerank={h['rerank']:.3f}" if "rerank" in h else ""
            return f"[{n}] sim={sim}{rr}"
        sources += f"\n\n(debug) {why} ; " + " | ".join(fmt(n, h) for n, h in enumerate(hits, 1))
    if abstain:
        return f"{NO_ANSWER}\n({why})", sources, True
    context = "\n\n".join(
        f"[{n}] ({h['meta']['type']}) {h['meta']['url']}\n{h['text']}" for n, h in enumerate(hits, 1)
    )
    text = complete(f"Extraits :\n\n{context}\n\nQuestion : {question}", system=SYSTEM)
    return text, sources, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("-k", type=int, default=6)
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--min-sim", type=float, help="seuil de similarité (sans reranker), défaut : RAG_MIN_SIM")
    ap.add_argument("--min-rerank", type=float, help="seuil du reranker (0 à 1), défaut : RAG_MIN_RERANK")
    ap.add_argument("--max-per-source", type=int, help="extraits max par source (0 = sans plafond), défaut : RAG_MAX_PER_SOURCE")
    ap.add_argument("--debug", action="store_true", help="affiche les scores de pertinence")
    args = ap.parse_args()

    def run(q):
        text, sources, abstained = answer(q, args.k, args.rerank, args.min_sim, args.min_rerank,
                                          args.max_per_source, args.debug)
        label = "Pages les plus proches" if abstained else "Sources"
        print(f"\n{text}\n\n{label} :\n{sources}\n")

    if args.question:
        run(args.question)
    else:
        while (q := input("Question (vide pour quitter) > ").strip()):
            run(q)


if __name__ == "__main__":
    main()
