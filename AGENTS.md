# AGENTS.md

Instructions pour les agents de code (et les contributeurs) qui travaillent sur ce dépôt.
Ce projet suit le **Spec Driven Development** (SDD) : la spec fait foi, le code la suit.

| Document | Rôle |
|---|---|
| [`specs/constitution.md`](specs/constitution.md) | Principes non négociables |
| [`specs/001-rag-site-statique/spec.md`](specs/001-rag-site-statique/spec.md) | **Quoi / pourquoi** : histoires, exigences (FR/NFR), scénarios d'acceptation (AS), critères de réussite (SC) |
| [`specs/001-rag-site-statique/plan.md`](specs/001-rag-site-statique/plan.md) | **Comment** : architecture, composants, modèle de données, décisions |
| [`specs/001-rag-site-statique/tasks.md`](specs/001-rag-site-statique/tasks.md) | Tâches `T0xx` rattachées aux exigences, avec leur état |

## Le projet en bref

RAG (Retrieval-Augmented Generation) pour un **site statique Jekyll** construit (HTML + PDF + images).
Pipeline en trois commandes : `index.py` (indexation) → `ask.py` (questions) → `eval.py` (mesure du recall@k).
Langue du contenu et des réponses : **français**. Tout tourne en local sauf l'appel au LLM, qui est
**indépendant du fournisseur** (`llm.py`).

## Workflow SDD (à suivre pour toute évolution)

1. Lire `specs/constitution.md`, puis la spec concernée. Ne pas coder une exigence qui n'est pas dans la spec.
2. Si le besoin change : **modifier `spec.md` d'abord** (exigence, scénario d'acceptation, cas limite), puis `plan.md`, puis ajouter les tâches dans `tasks.md`.
3. Implémenter en citant les identifiants (`FR-0xx`, `AS x.y`, `T0xx`) dans les messages de commit et les descriptions de PR.
4. Écrire ou mettre à jour le test correspondant à chaque scénario d'acceptation touché.
5. Cocher la tâche **uniquement** quand ses scénarios passent. Les points `[NEEDS CLARIFICATION]` se posent à l'utilisateur, ils ne se devinent pas.
6. En cas d'écart code/spec, corriger la spec en premier, avec l'accord de l'utilisateur.

## Structure

| Fichier | Rôle |
|---|---|
| `index.py` | Extraction HTML/PDF/images, découpage par section, embeddings, écriture dans Chroma |
| `common.py` | Embeddings (préfixes), accès Chroma, garde-fou du modèle (`index_meta.json`), BM25 lemmatisé, `retrieve()` (RRF, dédoublonnage, plafond par source, reranker), `should_abstain()` |
| `llm.py` | Seul point d'accès au LLM : `complete(prompt, system, image_jpeg, max_tokens)` |
| `ask.py` | Question → `retrieve()` → refus si pertinence trop faible, sinon `complete()` → réponse avec sources |
| `eval.py` | Questions (classeur ou CSV) → recall@k, MRR, échecs, refus, calibrage des seuils, `--compare`, `--csv`, `--min-recall` |
| `tests/` | Suite `pytest` (faux encodeur lexical et faux reranker : aucun modèle à télécharger) |
| `Dockerfile`, `docker-compose.yml` | Exécution en conteneur (PyTorch CPU, utilisateur non-root) |

## Commandes

```bash
python -m venv venv && source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env                     # configurer LLM_PROVIDER / LLM_MODEL / LLM_API_KEY

python index.py <dossier_site> --base-url https://monsite.fr [--full] [--fast-pdf] [--no-pdf] [--images] [--exclude 'motif/*']
python ask.py "question" [--rerank] [-k 6] [--debug] [--min-sim X] [--min-rerank X] [--max-per-source N]
python eval.py rag_site_statique.xlsx [--k 5] [--rerank] [--compare] [--csv detail.csv] [--min-recall 0.8]

python -m pip install -r requirements-dev.txt && python -m pytest -q     # ~50 tests, quelques secondes
```

**Avant de rendre un changement** : `python -m pytest -q`. Les tests utilisent un faux encodeur (sac de mots haché)
et un faux reranker (`tests/conftest.py`) : ils vérifient la **mécanique**, pas la **qualité** de la recherche.
Tout changement qui touche la recherche (chunks, fusion, seuils, tokenisation, modèles) se **mesure avec `eval.py`**
sur de vraies questions, avant et après ; ne pas se fier aux seuls tests.

## Règles à respecter

- **Aucun fournisseur de LLM en dur.** Tout appel au LLM passe par `llm.complete()`. Aucun nom de modèle par
  défaut dans le code : `LLM_MODEL` est obligatoire. Pour un nouveau fournisseur, ajouter une fonction
  `_complete_xxx` dans `llm.py` et l'enregistrer dans `PROVIDERS`. Imports des SDK **paresseux** (dans la fonction).
- **Aucun secret dans le dépôt.** Clés dans `.env` (ignoré par Git et Docker). Ne jamais journaliser une clé.
- **Messages utilisateur en français** (sorties console, erreurs). Code et noms de variables : cohérents avec l'existant.
- **Dépendances** : `pymupdf4llm<2` est **obligatoire** (la 2.0 est un paquet vide). Garder `requirements.txt` minimal ;
  les SDK de fournisseurs de LLM sont optionnels.
- **Échec explicite** : une erreur de configuration ou de chemin doit s'arrêter avec un message clair
  (`sys.exit` / `SystemExit`), jamais produire un résultat vide en silence.
- **Erreur propre à un fichier = signaler et continuer** (spec FR-018 à FR-022) : le traitement de chaque fichier
  d'`index.py` reste dans son `try/except Exception` ; extraire **avant** de supprimer l'ancienne version ; ne jamais
  laisser d'état partiel ; ne jamais capturer `KeyboardInterrupt`. Aucune modification de l'index avant la validation du dossier.
- **Rétrocompatibilité de l'index** : tout changement du format des chunks (taille, préfixe, métadonnées,
  identifiants) ou du modèle d'embeddings impose un `--full`. Le signaler dans le README.

## Pièges connus

- **Seuils de refus** (`RAG_MIN_SIM` 0,30 ; `RAG_MIN_RERANK` 0,01) : valeurs de départ **non calibrées** sur le site réel.
  Un seuil trop haut refuse à tort (faux refus), trop bas laisse passer le hors-sujet. Calibrer avec des questions
  `HORS-SUJET` dans `eval.py`. La similarité cosinus n'a pas la même échelle d'un modèle d'embeddings à l'autre.
- `embed(texts, kind)` : `kind="query"` pour une question, `"doc"` (défaut) pour l'indexation. Ne jamais embedder une
  question avec `kind="doc"` (préfixes e5). `index_meta.json` mémorise le modèle et le préfixe de documents : si l'un change,
  la recherche et l'indexation incrémentale s'arrêtent ; `index.py --full` reconstruit.
- `tokenize()` sert au BM25 **et** au dédoublonnage ; changer le lemmatiseur ou les mots vides n'exige pas de réindexer.
- `retrieve()` renvoie `{hits, best_sim, best_rerank}` ; `search()` ne renvoie que les extraits (compatibilité).

- Le dossier de base `db/` est **relatif au répertoire courant** ; `RAG_DB` permet de fixer un chemin absolu.
- Les fichiers **exclus** (`--no-pdf`, `--exclude`) ne sont pas traités mais **restent dans l'index** ;
  seul `--full` les retire. Ce comportement est voulu.
- `manifest.json` n'est écrit qu'**à la fin** de l'indexation : un plantage en cours force un retraitement complet
  (sans doublons, car on supprime par `source` avant de réinsérer).
- Changer `--base-url` ne met pas à jour les URLs déjà stockées → relancer avec `--full`.
- Pour OpenAI et les serveurs compatibles, `max_tokens` est volontairement **omis** (nom du paramètre variable
  selon les modèles). Pour Anthropic il est requis.
- L'index BM25 est reconstruit en mémoire à chaque processus ; son cache ne se base que sur le nombre de chunks.
- `os.walk(..., followlinks=True)` est utilisé pour suivre les liens symboliques ; un lien cassé apparaît comme un fichier
  absent et est signalé sans arrêt. `SKIP_DIRS` et les dossiers contenant `pyvenv.cfg` ne sont jamais parcourus (sinon les `.md`/`.txt`
  des dépendances polluent l'index).
- Formats indexés : `.html`, `.htm`, `.pdf`, `.md`, `.txt` (`SITE_EXT`). Les `.txt` n'interprètent pas `#` comme un titre ;
  les `.md` retirent l'en-tête YAML. Les fichiers texte sont lus en UTF-8, sinon Windows-1252.
- Dans Docker, pas de Tesseract : pas d'OCR. Utiliser `--fast-pdf` ou accepter les pages vides signalées.

## Ce qu'il ne faut pas faire sans demande explicite

- Changer le modèle d'embeddings par défaut, la taille des chunks ou l'algorithme de fusion (impact sur la qualité mesurée).
- Ajouter un serveur de base de données ou un service externe obligatoire : le projet reste **local et sans serveur**.
- Envoyer le contenu du site à un service tiers autre que le LLM configuré, et seulement pour les extraits d'une question.
