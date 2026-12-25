"""Évalue la recherche à partir de questions dont on connaît la page attendue.

Entrée : la feuille « Évaluation » du classeur Excel (colonne A = question, colonne B = URL ou fragment d'URL attendu)
         ou un CSV à deux colonnes `question;attendu` (séparateur , ou ;).
         Mettre `HORS-SUJET` en colonne B pour une question dont la réponse n'est PAS sur le site :
         elle sert à calibrer le refus de répondre.

Mesures : recall@1/3/5/10, MRR, questions échouées (avec ce qui est remonté à la place), faux refus et refus
          corrects, tableau de calibrage des seuils.

Usage :
    python eval.py rag_site_statique.xlsx                    # configuration courante (comme ask.py)
    python eval.py rag_site_statique.xlsx --rerank           # avec reranker
    python eval.py questions.csv --compare                   # compare vecteurs / mots-clés / hybride / reranker
    python eval.py rag_site_statique.xlsx --csv detail.csv --min-recall 0.8   # pour la CI (code de sortie 1 sinon)
"""
import argparse
import csv
import sys

from common import MIN_RERANK, MIN_SIM, retrieve, should_abstain

FIRST, LAST = 5, 34        # lignes de données de la feuille Excel
DEPTH = 20                 # profondeur de recherche pour calculer le rang
OUT_OF_SCOPE = {"hors-sujet", "hors sujet", "(aucune)", "aucune"}


# ----------------------------------------------------------- Fonctions pures -----
def rank_of(urls, expected):
    """Rang (à partir de 1) du premier résultat dont l'URL contient `expected`, 0 si absent."""
    return next((i for i, u in enumerate(urls, 1) if expected in u), 0)


def compute_metrics(ranks, ks=(1, 3, 5, 10), depth=DEPTH):
    """recall@k et MRR sur une liste de rangs (0 = non trouvé)."""
    n = len(ranks)
    if n == 0:
        return {f"recall@{k}": 0.0 for k in ks} | {"mrr": 0.0, "n": 0}
    out = {f"recall@{k}": sum(1 for r in ranks if 0 < r <= k) / n for k in ks}
    out["mrr"] = sum(1 / r for r in ranks if 0 < r <= depth) / n
    out["n"] = n
    return out


def calibration(in_scores, out_scores, grid):
    """Pour chaque seuil : part des questions pertinentes refusées à tort, part des hors-sujet refusés à raison."""
    rows = []
    for t in grid:
        false_refusal = sum(s < t for s in in_scores) / len(in_scores) if in_scores else 0.0
        right_refusal = sum(s < t for s in out_scores) / len(out_scores) if out_scores else 0.0
        rows.append((t, false_refusal, right_refusal))
    return rows


def recommend_threshold(rows):
    """Plus grand seuil qui ne refuse aucune question pertinente (sinon None)."""
    ok = [t for t, false_refusal, _ in rows if false_refusal == 0]
    return max(ok) if ok else None


# ---------------------------------------------------------------- Entrées -----
def load_cases(path):
    """Liste de (question, attendu, ligne_excel_ou_None)."""
    cases = []
    if path.lower().endswith((".csv", ".txt")):
        with open(path, newline="", encoding="utf-8-sig") as f:
            sample = f.read(2048)
            f.seek(0)
            delim = ";" if sample.count(";") > sample.count(",") else ","
            for row in csv.reader(f, delimiter=delim):
                if len(row) >= 2 and row[0].strip() and row[0].strip().lower() not in ("question", "questions"):
                    cases.append((row[0].strip(), row[1].strip(), None))
        return cases
    from openpyxl import load_workbook
    ws = load_workbook(path)["Évaluation"]
    for r in range(FIRST, LAST + 1):
        q, exp = ws.cell(r, 1).value, ws.cell(r, 2).value
        if q and exp:
            cases.append((str(q).strip(), str(exp).strip(), r))
    return cases


# ------------------------------------------------------------ Configurations -----
def configurations(compare, rerank):
    current = {"mode": "hybrid", "rerank": rerank}
    if not compare:
        return {"courante": current}
    return {
        "vecteurs seuls": {"mode": "vector", "rerank": False, "max_per_source": 0},
        "mots-clés seuls": {"mode": "bm25", "rerank": False, "max_per_source": 0},
        "hybride sans plafond": {"mode": "hybrid", "rerank": False, "max_per_source": 0},
        "hybride (défaut)": {"mode": "hybrid", "rerank": False},
        "hybride + reranker": {"mode": "hybrid", "rerank": True},
    }


def run_config(cases, cfg):
    """Interroge chaque question ; renvoie la liste de dicts de résultats."""
    out = []
    for q, exp, row in cases:
        res = retrieve(q, k=DEPTH, **cfg)
        urls = [h["meta"]["url"] for h in res["hits"]]
        oos = exp.lower() in OUT_OF_SCOPE
        abstain, _ = should_abstain(res)
        signal = res["best_rerank"] if res["best_rerank"] is not None else res["best_sim"]
        out.append({"question": q, "expected": exp, "row": row, "oos": oos, "urls": urls,
                    "rank": 0 if oos else rank_of(urls, exp), "abstain": abstain, "signal": signal,
                    "best_sim": res["best_sim"], "best_rerank": res["best_rerank"]})
    return out


def summarize(results):
    in_scope = [r for r in results if not r["oos"]]
    oos = [r for r in results if r["oos"]]
    m = compute_metrics([r["rank"] for r in in_scope])
    m["faux_refus"] = sum(r["abstain"] for r in in_scope) / len(in_scope) if in_scope else 0.0
    m["refus_corrects"] = sum(r["abstain"] for r in oos) / len(oos) if oos else None
    m["n_oos"] = len(oos)
    return m


def fmt_pct(x):
    return "   - " if x is None else f"{x:5.0%}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fichier", help="classeur .xlsx (feuille « Évaluation ») ou CSV")
    ap.add_argument("--out", default="evaluation_resultats.xlsx", help="classeur de sortie (rangs en colonne C)")
    ap.add_argument("--k", type=int, default=5, help="k du recall affiché dans le classeur et du seuil --min-recall")
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--compare", action="store_true", help="compare plusieurs modes de recherche")
    ap.add_argument("--csv", metavar="FICHIER", help="exporte le détail par question et par configuration")
    ap.add_argument("--min-recall", type=float, metavar="X",
                    help="code de sortie 1 si le recall@k de la configuration courante est inférieur à X (CI)")
    args = ap.parse_args()

    cases = load_cases(args.fichier)
    if not cases:
        sys.exit("Aucune question à évaluer (colonnes A et B à remplir ; voir l'en-tête de eval.py).")

    configs = configurations(args.compare, args.rerank)
    all_results = {name: run_config(cases, cfg) for name, cfg in configs.items()}
    summaries = {name: summarize(res) for name, res in all_results.items()}

    n_oos = next(iter(summaries.values()))["n_oos"]
    print(f"\n{len(cases) - n_oos} question(s) pertinente(s), {n_oos} hors-sujet\n")
    head = f"{'configuration':<22} {'rec@1':>6} {'rec@3':>6} {'rec@5':>6} {'rec@10':>7} {'MRR':>6} {'faux refus':>11} {'refus corrects':>15}"
    print(head + "\n" + "-" * len(head))
    for name, m in summaries.items():
        print(f"{name:<22} {m['recall@1']:>6.0%} {m['recall@3']:>6.0%} {m['recall@5']:>6.0%} {m['recall@10']:>7.0%} "
              f"{m['mrr']:>6.2f} {fmt_pct(m['faux_refus']):>11} {fmt_pct(m['refus_corrects']):>15}")

    main_name = "hybride (défaut)" if args.compare else "courante"
    main_res = all_results[main_name]

    failed = [r for r in main_res if not r["oos"] and not (0 < r["rank"] <= args.k)]
    if failed:
        print(f"\nQuestions échouées pour « {main_name} » (page attendue absente du top {args.k}) :")
        for r in failed:
            print(f"  - {r['question']}\n      attendu : {r['expected']}  | rang : {r['rank'] or 'absent'}"
                  f"\n      remonté : {', '.join(r['urls'][:3]) or '(rien)'}")
    wrong = [r for r in main_res if r["oos"] and not r["abstain"]]
    if wrong:
        print(f"\nHors-sujet NON refusés pour « {main_name} » (le LLM serait appelé) :")
        for r in wrong:
            print(f"  - {r['question']}  (meilleur score : {r['signal']:.3f})" if r["signal"] is not None
                  else f"  - {r['question']}")

    # Calibrage du seuil, sur la configuration courante
    use_rerank = configs[main_name].get("rerank")
    in_s = [r["signal"] for r in main_res if not r["oos"] and r["signal"] is not None]
    out_s = [r["signal"] for r in main_res if r["oos"] and r["signal"] is not None]
    if out_s and in_s:
        grid = [0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5] if use_rerank else [x / 100 for x in range(20, 85, 5)]
        rows = calibration(in_s, out_s, grid)
        name = "RAG_MIN_RERANK" if use_rerank else "RAG_MIN_SIM"
        print(f"\nCalibrage du seuil ({name}, actuel : {MIN_RERANK if use_rerank else MIN_SIM}) :")
        print("  seuil   faux refus   refus corrects")
        for t, fr, rr in rows:
            print(f"  {t:<7} {fr:>9.0%} {rr:>14.0%}")
        best = recommend_threshold(rows)
        print(f"  -> seuil le plus strict sans faux refus : {best if best is not None else 'aucun (revoir le jeu de questions)'}")
    elif n_oos == 0:
        print("\n(Ajoutez des questions « HORS-SUJET » en colonne B pour calibrer le refus de répondre.)")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["configuration", "question", "attendu", "hors_sujet", "rang", "refus", "best_sim", "best_rerank", "top1"])
            for name, res in all_results.items():
                for r in res:
                    w.writerow([name, r["question"], r["expected"], int(r["oos"]), r["rank"], int(r["abstain"]),
                                "" if r["best_sim"] is None else f"{r['best_sim']:.4f}",
                                "" if r["best_rerank"] is None else f"{r['best_rerank']:.4f}",
                                r["urls"][0] if r["urls"] else ""])
        print(f"\nDétail exporté : {args.csv}")

    if args.fichier.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(args.fichier)
        ws = wb["Évaluation"]
        ws["G2"] = args.k
        for r in main_res:
            if r["row"]:   # hors-sujet : cellule laissée vide pour rester hors du calcul du recall
                ws.cell(r["row"], 3).value = None if r["oos"] else r["rank"]
        wb.save(args.out)
        print(f"Rangs écrits dans {args.out} (colonne C ; le recall se recalcule à l'ouverture dans Excel).")

    recall = summaries[main_name].get(f"recall@{args.k}", compute_metrics(
        [r["rank"] for r in main_res if not r["oos"]], ks=(args.k,))[f"recall@{args.k}"])
    if args.min_recall is not None and recall < args.min_recall:
        print(f"\nÉCHEC : recall@{args.k} = {recall:.0%} < {args.min_recall:.0%}")
        sys.exit(1)


if __name__ == "__main__":
    main()
