# Tâches — RAG pour site statique Jekyll

Dérivées de [`spec.md`](spec.md) et [`plan.md`](plan.md). `[x]` = réalisé, `[ ]` = à faire.
`[P]` = parallélisable. Chaque tâche renvoie aux exigences (FR / NFR) ou scénarios (AS) qu'elle couvre.

## Phase 1 — Socle
- [x] T001 Structure du dépôt, `requirements.txt` (avec `pymupdf4llm<2`), `.env.example`, `.gitignore` — NFR-005
- [x] T002 `common.py` : modèle d'embeddings, collection Chroma persistante (cosinus), dossier `RAG_DB` — NFR-001
- [x] T003 `llm.py` : interface `complete()`, fournisseurs `openai` (compatible) et `anthropic`, `LLM_MODEL` obligatoire — FR-012, AS4.1–4.4

## Phase 2 — Indexation (US2, US3)
- [x] T010 Extraction HTML (`<main>`/`<article>`/`<body>`, retrait du bruit) → Markdown — FR-002
- [x] T011 Découpage par section avec préfixe de titres, taille bornée — FR-003
- [x] T012 Extraction PDF par page, numéros de page, signalement des pages sans texte — FR-004
- [x] T013 Construction des URLs citables (`--base-url`, `index.html` → dossier, `#page=N`) — FR-005
- [x] T014 Manifeste SHA-256, suppression par `source`, nettoyage des fichiers disparus — FR-006, AS2.2–2.4
- [x] T015 Validation du dossier et message explicite si vide ou inexistant — FR-013
- [x] T016 Progression fichier par fichier + `--fast-pdf` — AS2.5, AS3.5, NFR-003
- [x] T017 Options `--no-pdf`, `--no-images`, `--exclude` ; fichiers exclus conservés — FR-010, AS3.1–3.4
- [x] T018 Images : collecte, déduplication, redimensionnement, description via LLM, cache — FR-011, NFR-006

## Phase 3 — Recherche et réponse (US1)
- [x] T020 Recherche hybride (vecteurs + BM25) avec fusion RRF — FR-007
- [x] T021 Reranker optionnel (`--rerank`) — FR-007
- [x] T022 `ask.py` : contexte numéroté, prompt système, citations, mode interactif — FR-008, FR-009, AS1.1–1.4

## Phase 4 — Évaluation (US5)
- [x] T030 Classeur Excel : architecture, plan, inventaire, jeu d'évaluation — FR-014
- [x] T031 `eval.py` : rang par question, recall@k, écriture dans un nouveau classeur — AS5.1, AS5.2

## Phase 5 — Déploiement (US6)
- [x] T040 `Dockerfile` (PyTorch CPU, non-root, volume `/data`) et `docker-compose.yml` — FR-015, AS6.2
- [ ] T041 **Valider la construction de l'image** et un cycle index → question en conteneur — AS6.1 *(jamais exécuté : pas de démon Docker à la rédaction)*

## Phase 5b — Formats texte et robustesse (US7, US8)
- [x] T070 Lecture `.md` / `.txt` avec détection d'encodage, retrait de l'en-tête YAML, titre, découpage — FR-016, FR-017, AS7.1–7.4
- [x] T071 Options `--no-md`, `--no-txt` ; élagage de `.git`, `node_modules`, `venv`… — FR-001, FR-010, AS7.5, AS7.6
- [x] T072 Traitement fichier par fichier dans un `try/except` : avertissement, poursuite, récapitulatif final — FR-018, AS8.1, AS8.2, AS8.4
- [x] T073 Extraction avant suppression ; conservation de l'ancienne version ou nettoyage sans état partiel — FR-019, AS8.3
- [x] T074 Images introuvables signalées ; échec de description non bloquant — FR-020, AS8.5
- [x] T075 Manifeste et cache illisibles reconstruits avec avertissement — FR-021, AS8.6
- [x] T076 `--full` exécuté seulement après validation du dossier — FR-022, AS8.7
- [x] T077 Vérification manuelle sur mini-site (lien cassé, PDF corrompu, image absente, `node_modules`, `venv`, `.txt` en Windows-1252, `.md` avec en-tête) — SC-006
- [x] T078 [P] Convertir ce scénario de T077 en tests `pytest` automatisés (fait avec T087)

## Phase 5c — Qualité de la recherche (US9 à US13)
- [x] T080 **Évaluation enrichie** : recall@1/3/5/10, MRR, échecs détaillés, questions `HORS-SUJET`, calibrage, `--compare`, `--csv`, `--min-recall`, entrée CSV — FR-028, AS13.1–13.5
- [x] T081 Refus de répondre sous seuil dans `ask.py` (`RAG_MIN_SIM`, `RAG_MIN_RERANK`, options, `--debug`) — FR-023, AS9.1–9.3
- [x] T082 BM25 lemmatisé (Snowball français), mots vides, nombres conservés, désactivable — FR-024, AS10.1–10.3
- [x] T083 Garde-fou du modèle d'embeddings (`index_meta.json`, `--full`, index ancien) — FR-025, AS11.1–11.3
- [x] T084 Préfixes `query:`/`passage:` (auto pour e5) et variables de surcharge — FR-026, AS11.4
- [x] T085 Dédoublonnage (Jaccard) et plafond par source avec complément — FR-027, AS12.1–12.2
- [x] T086 `retrieve()` exposant `best_sim`, `best_rerank`, scores par extrait, modes `vector`/`bm25`/`hybrid` — FR-007, FR-023
- [x] T087 Tests `pytest` (51) : indexation, récupération, garde-fou, refus, évaluation — T050 (en partie), T078

## Phase 6 — Qualité (à faire)
- [ ] T090 **Calibrer les seuils sur le site réel** : ajouter des questions `HORS-SUJET` au classeur, lancer `eval.py` (avec et sans `--rerank`), fixer `RAG_MIN_SIM` / `RAG_MIN_RERANK` — SC-005
- [x] T050 [P] Suite `pytest` reprenant les scénarios AS2.1–2.4, AS3.1–3.4 avec faux encodeur déterministe (mini-site) — Constitution VI *(fait avec T087 ; reste AS4.3–4.4 pour `llm.py`, voir T051)*
- [ ] T051 [P] Test de `llm.py` contre un faux serveur compatible OpenAI (texte, image, modèle manquant)
- [ ] T052 Test d'intégration optionnel de la voie `anthropic` avec une clé de test — AS4.2 *(voie jamais testée avec un appel réel)*
- [ ] T053 Constituer le jeu d'**au moins 30 questions réelles** et mesurer le recall@5 de référence — SC-001
- [ ] T054 Mesurer SC-003 (citations valides) et SC-005 (refus hors sujet, via les questions `HORS-SUJET` de `eval.py`) sur ce jeu
- [ ] T055 Intégration continue : `pytest`, `eval.py --min-recall`, build Docker

## Phase 7 — Évolutions candidates (à arbitrer, voir spec §8)
- [ ] T060 OCR des PDF scannés (Tesseract / `ocrmypdf` / modèle de vision) + installation dans l'image Docker
- [ ] T061 Écriture incrémentale du manifeste (reprise après plantage sans retraitement complet) — NFR-004
- [ ] T062 Stocker le chemin relatif et composer l'URL à la requête (supprime le `--full` après changement de `--base-url`)
- [ ] T063 Persister l'index BM25 / invalider son cache par empreinte de contenu
- [ ] T064 API HTTP (FastAPI) hébergée à part + widget de chat pour le site statique
- [ ] T065 Mémoire de conversation (reformulation de la question avec l'historique)

## Règle de mise à jour
Une évolution suit l'ordre **spec → plan → tâches → code → test**. Une tâche n'est cochée que lorsque ses scénarios
d'acceptation passent. Toute divergence code/spec se corrige dans la spec d'abord.
