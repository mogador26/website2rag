# Plan technique — RAG pour site statique Jekyll

> Spec Driven Development : ce plan répond au **COMMENT** de [`spec.md`](spec.md) (le QUOI/POURQUOI) et se décline en [`tasks.md`](tasks.md).
> Principes directeurs : [`../constitution.md`](../constitution.md).

| | |
|---|---|
| Version | 1.0 |
| Statut | Reflète l'implémentation actuelle du dépôt ; en cas d'écart avec la spec, la spec fait foi |
| Langue cible | Français |

---

## 1. Objet et périmètre

### 1.1 Objectif
Permettre d'interroger en langage naturel le contenu d'un site statique (≈ 45 Mo : 63 pages HTML, 36 PDF, images)
et d'obtenir des réponses **fondées uniquement sur ce contenu**, avec **citation des pages et des PDF** (numéro de page inclus).

### 1.2 Dans le périmètre
- Indexation d'un dossier de site **construit** ou de documents (`.html`, `.pdf`, `.md`, `.txt`, images), de façon incrémentale et tolérante aux fichiers défaillants.
- Recherche hybride (sémantique + mots-clés) et reranking optionnel.
- Génération de réponses par un LLM **choisi par configuration**.
- Mesure de la qualité de recherche (recall@k) à partir d'un jeu de questions.
- Exécution locale ou en conteneur Docker.

### 1.3 Hors périmètre (actuel)
- OCR des PDF scannés (signalés, non indexés).
- Interface web ou API HTTP (CLI uniquement).
- Authentification, multi-utilisateurs, historique de conversation.
- Rendu des gabarits Jekyll dans les `.md` (Liquid, includes) : les `.md` sont indexés comme texte brut, cités par l'URL du fichier source.

---

## 2. Exigences

### 2.1 Fonctionnelles
| ID | Exigence |
|---|---|
| F1 | Indexer HTML (contenu de `<main>`/`<article>`), PDF (par page) et, en option, les images (description par un LLM multimodal). |
| F2 | Ne retraiter que les fichiers modifiés ou supprimés entre deux exécutions (manifeste de hachages). |
| F3 | Répondre en français, uniquement à partir des extraits récupérés, en citant les sources `[n]` et leurs URLs. |
| F4 | Indiquer explicitement quand l'information est absente des extraits. |
| F5 | Permettre d'exclure des contenus : `--no-pdf`, `--no-images`, `--exclude MOTIF` (répétable). |
| F6 | Permettre une extraction PDF rapide (`--fast-pdf`) au détriment de la mise en page. |
| F7 | Évaluer la recherche via la feuille « Évaluation » du classeur Excel (rang obtenu, recall@k). |
| F8 | Construire des URLs citables à partir d'une base configurable (`--base-url`), avec ancre `#page=N` pour les PDF. |

### 2.2 Non fonctionnelles
| ID | Exigence |
|---|---|
| N1 | **Indépendance vis-à-vis du fournisseur de LLM** : changement par variables d'environnement, sans modifier le code. |
| N2 | **Local par défaut** : embeddings, reranker et stockage vectoriel fonctionnent sans service externe. |
| N3 | **Confidentialité** : seuls les extraits d'une question (et, avec `--images`, les images) sont envoyés au LLM configuré. |
| N4 | **Échec explicite** : erreurs de configuration ou de chemin signalées clairement, jamais de résultat vide silencieux. |
| N5 | **Observabilité** : progression de l'indexation affichée fichier par fichier, avec temps écoulé. |
| N6 | **Reproductibilité** : image Docker non-root, dépendances épinglées là où c'est nécessaire (`pymupdf4llm<2`). |
| N7 | **Coût maîtrisé** : descriptions d'images mises en cache ; images décoratives ou < 5 Ko ignorées. |

---

## 3. Architecture

### 3.1 Vue d'ensemble

```mermaid
flowchart LR
    subgraph Indexation["index.py"]
        S[Site construit<br/>HTML · PDF · images] --> X[Extraction]
        X --> C[Découpage par section]
        C --> E[Embeddings bge-m3]
    end
    E --> DB[(Chroma<br/>db/)]
    M[manifest.json] <--> X
    IC[images_cache.json] <--> X

    subgraph Requête["ask.py"]
        Q[Question] --> H[Recherche hybride<br/>vecteurs + BM25 + RRF]
        DB --> H
        H --> R[Reranker optionnel]
        R --> L[llm.complete]
        L --> A[Réponse + sources]
    end
    X -. images .-> L
    EV[eval.py] --> H
```

### 3.2 Choix technologiques

| Besoin | Choix | Justification |
|---|---|---|
| Extraction HTML | BeautifulSoup + markdownify | Contrôle fin du contenu (`<main>`/`<article>`, suppression du bruit) et conservation des titres |
| Extraction PDF | `pymupdf4llm` 1.x (ou `pymupdf` brut avec `--fast-pdf`) | Sortie Markdown par page ; mode rapide en secours |
| Embeddings | `BAAI/bge-m3` via sentence-transformers | Multilingue, très bon en français, local |
| Stockage | Chroma persistant (SQLite + HNSW, distance cosinus) | Sans serveur, adapté à ~10⁴ chunks |
| Mots-clés | `rank-bm25` reconstruit en mémoire | Complète le sémantique sur noms propres et références |
| Fusion | Reciprocal Rank Fusion (k = 60) | Simple, sans réglage de poids |
| Reranker | `BAAI/bge-reranker-v2-m3` (CrossEncoder), optionnel | Gain de précision au prix de la latence |
| LLM | Couche `llm.py` (API compatible OpenAI ou Anthropic) | N1 |

---

## 4. Conception détaillée des composants

### 4.1 `index.py` — indexation
**Entrées** : dossier du site, options (`--base-url`, `--full`, `--images`, `--no-images`, `--no-pdf`, `--exclude`, `--fast-pdf`).

**Étapes**
1. Validation du dossier **avant toute modification de l'index** ; chargement tolérant du manifeste et du cache (JSON illisible → reconstruit avec avertissement) ; parcours par `os.walk(followlinks=True)` des `.html`, `.htm`, `.pdf`, `.md`, `.txt`, en élaguant `.git`, `node_modules`, `__pycache__`, `venv`, `.venv` et tout dossier contenant `pyvenv.cfg`. Arrêt explicite si le dossier est absent ou sans fichier exploitable. Le vidage de `--full` n'a lieu qu'ensuite.
2. Application des exclusions (`fnmatch` sur le chemin relatif). Les fichiers exclus déjà connus sont **conservés** dans le manifeste.
3. Pour chaque fichier, **dans un bloc `try`** : hachage SHA-256 ; si identique au manifeste, ignoré. Sinon **extraction et découpage d'abord**, puis seulement suppression des chunks de la même `source` et réinsertion. Toute exception est capturée (voir 4.1.1).
4. **HTML** : racine = `<main>`, sinon `<article>`, sinon `<body>` (avec retrait de `header`/`footer`). Retrait de `script`, `style`, `nav`, `aside`, `form`, `noscript`, `svg`, `iframe`. Conversion en Markdown (titres ATX).
5a. **Markdown (`.md`)** : lecture UTF-8 (sinon Windows-1252), retrait de l'en-tête YAML (`---` … `---`), titre = `title` de l'en-tête, sinon premier `# `, sinon nom du fichier ; découpage comme le HTML (`markdown_chunks`). Type `md`.
5b. **Texte (`.txt`)** : même lecture ; titre = nom du fichier ; découpage par paragraphes (`split_long`), sans notion de titre. Type `txt`.
5. **PDF** : une entrée par page ; pages sans texte comptées (`pdf_sans_texte`) et signalées.
6. **Découpage** (`markdown_chunks`) : une section par titre, chemin hiérarchique `Titre de page > H1 > H2`, préfixé à chaque chunk. Sections > **1 800 caractères** (~450 tokens) scindées par paragraphes avec chevauchement d'un paragraphe court (< 300 car.). Chunks < **30 caractères** écartés. Les blocs de code ne sont pas pris pour des titres.
7. **Images** (si `--images`) : collectées depuis les pages, dédupliquées, ignorées si < 5 Ko ou exclues ; redimensionnées (≤ 1 568 px, JPEG q85) ; décrites via `llm.complete(image_jpeg=…)` ; réponse `DECORATIF` → non indexée ; descriptions mises en cache par hash d'image.
8. Embeddings par lots de 64 chunks, insertion dans Chroma.
9. Suppression des fichiers disparus du site ; écriture du manifeste **en fin de traitement**.
10. Récapitulatif : compteurs, pages PDF sans texte, images référencées introuvables (10 premières), fichiers ignorés avec leur cause (20 premiers).

#### 4.1.1 Tolérance aux fichiers défaillants (FR-018 à FR-022)
Chaque fichier (et chaque image) est traité dans un `try/except Exception` ; `KeyboardInterrupt` n'est pas capturé (Ctrl+C arrête toujours). En cas d'exception :

| Moment de l'échec | Effet sur l'index | Manifeste |
|---|---|---|
| Avant toute modification (lecture, hachage, extraction, découpage) | Version précédente **conservée** | Ancienne entrée reprise |
| Après suppression des anciens fragments (embeddings, insertion) | Fragments du fichier **supprimés** (pas d'état partiel) | Entrée absente → retraité à la relance |

Les messages sont explicites en français ; un `FileNotFoundError` est expliqué (« lien symbolique cassé ou fichier supprimé pendant l'indexation »). Le code de sortie reste 0 : le récapitulatif fait foi.
*Écart assumé avec la constitution (IV)* : l'arrêt immédiat reste la règle pour les erreurs globales (dossier, dépendances, configuration du LLM) ; pour une erreur propre à un fichier, l'exigence d'explicitation est satisfaite par l'avertissement immédiat et le récapitulatif, jamais par le silence.

**URLs** : `index.html` → dossier parent ; préfixe `--base-url` s'il est fourni ; ancre `#page=N` pour les PDF.

### 4.2 `common.py` — recherche
- `embed(texts, kind="doc"|"query")` : modèle chargé paresseusement, vecteurs normalisés, lots de 16, **préfixe** selon `kind` (`prefixes()` : automatique pour les modèles e5 — `query: ` / `passage: ` —, surchargeable par `RAG_QUERY_PREFIX` / `RAG_DOC_PREFIX`, valeur vide admise).
- `collection()` : collection Chroma `site`, espace `cosine`, dossier `RAG_DB` ; un client par dossier est mis en cache.
- `check_index(col, writing, full)` : compare (modèle, préfixe de documents) à `index_meta.json`. Écart → arrêt explicite, sauf écriture avec `--full`. Index ancien sans fichier → avertissement unique ; en écriture, le fichier est créé.
- `tokenize(text)` : minuscules, mots vides français retirés, mots d'un caractère retirés (sauf chiffres), **lemmatisation Snowball française** (`snowballstemmer`, repli sur les mots entiers s'il est absent), accents retirés. Sert à l'index BM25 (reconstruit en mémoire, aucune réindexation) et au dédoublonnage.
- `retrieve(query, k, rerank, pool=30, mode, max_per_source)` → `{hits, best_sim, best_rerank}` :
  1. `mode` = `hybrid` (défaut), `vector` ou `bm25`.
  2. Top 30 vectoriel avec distances → `sim = 1 − distance` par extrait ; `best_sim` = meilleur voisin.
  3. Top 30 BM25, scores nuls écartés.
  4. Fusion RRF : `score = Σ 1 / (60 + rang)`.
  5. **`dedupe`** : retire les extraits dont le corps (hors ligne de contexte) a une similarité de Jaccard ≥ 0,9 avec un mieux classé.
  6. Reranker optionnel sur les 30 premiers (`rerank` ∈ [0, 1], sigmoïde du CrossEncoder) ; `best_rerank` = score du premier.
  7. **`diversify`** : plafond par source (`RAG_MAX_PER_SOURCE`, défaut 3), complété par les écartés si moins de `k` résultats.
- `should_abstain(res, min_sim, min_rerank)` → `(bool, raison)` : avec reranker, compare `best_rerank` à `RAG_MIN_RERANK` (0,01) ; sinon `best_sim` à `RAG_MIN_SIM` (0,30) ; sans signal, ne refuse pas. **Les seuils par défaut sont des points de départ, à calibrer avec `eval.py`.**
- `search()` est conservée pour compatibilité (liste des extraits).
- Le cache BM25 est invalidé lorsque le nombre de chunks ou le dossier change.

### 4.3 `llm.py` — abstraction LLM
Interface unique : `complete(prompt, system=None, image_jpeg=None, max_tokens=1000) -> str`.

| `LLM_PROVIDER` | Implémentation | Particularités |
|---|---|---|
| `openai` (défaut) | SDK `openai`, `chat.completions` | `LLM_BASE_URL` pour Ollama, LM Studio, vLLM, Mistral, Groq, OpenRouter… ; clé factice si serveur local ; `max_tokens` omis |
| `anthropic` | SDK `anthropic`, `messages.create` | `max_tokens` requis ; SDK à installer séparément |

`LLM_MODEL` est **obligatoire** (aucun défaut). Extension : ajouter `_complete_xxx` et l'enregistrer dans `PROVIDERS`.

### 4.4 `ask.py` — réponse
1. `retrieve(question, k=6, rerank, max_per_source)`.
2. `should_abstain` : si la pertinence est sous le seuil, **le LLM n'est pas appelé** ; sortie = message « aucune information pertinente » + raison + pages les plus proches (FR-023).
3. Sinon, contexte : extraits numérotés `[n] (type) url` + texte.
4. Prompt système : répondre en français, uniquement d'après les extraits, citer `[n]`, signaler l'absence d'information.
5. Sortie : réponse + liste des sources. Mode interactif si aucune question n'est passée. Options : `--min-sim`, `--min-rerank`, `--max-per-source`, `--debug` (scores par extrait).

### 4.5 `eval.py` — évaluation
Entrée : feuille « Évaluation » (lignes 5 à 34 : question en A, fragment d'URL attendu en B) ou CSV. Un `HORS-SUJET` en B marque une question sans réponse sur le site.
1. Pour chaque configuration (une seule par défaut, ou cinq avec `--compare`) : `retrieve(k=20)`, rang de la première URL contenant le fragment attendu (0 si absent).
2. Fonctions pures testées : `rank_of`, `compute_metrics` (recall@1/3/5/10, MRR), `calibration`, `recommend_threshold`.
3. Affichage : tableau des configurations, questions échouées (avec les trois premières URLs remontées), hors-sujet non refusés, tableau de calibrage du seuil (faux refus / refus corrects) et seuil le plus strict sans faux refus.
4. Sorties : classeur de résultats (rang en C, cellule vide pour les hors-sujet, `k` en G2), `--csv` (détail), `--min-recall X` (code de sortie 1 sous le seuil, pour la CI).

---

## 5. Modèle de données

### 5.1 Chunk (Chroma, collection `site`)
| Champ | Contenu |
|---|---|
| `id` | `<source>#<n>` (ex. `docs/tarifs.html#0`) |
| `document` | Texte du chunk, préfixé du chemin de titres |
| `embedding` | Vecteur normalisé (1 024 dimensions avec `bge-m3`) |
| `metadata.source` | Chemin relatif du fichier (ou `img:<chemin>` pour une image) |
| `metadata.url` | URL citable (avec `#page=N` pour les PDF) |
| `metadata.title` | Titre de la page, du PDF ou texte alternatif de l'image |
| `metadata.type` | `html`, `pdf` ou `image` |
| `metadata.page` | Numéro de page PDF, `0` sinon |

### 5.2 Fichiers annexes (dossier `RAG_DB`)
| Fichier | Contenu |
|---|---|
| `manifest.json` | `{ source: sha256 }` — état de l'index, clé `img:<chemin>` pour les images |
| `images_cache.json` | `{ sha256 image: description }` |
| `index_meta.json` | `{ embed_model, doc_prefix, query_prefix }` : modèle et préfixes de l'index (garde-fou FR-025) |
| `chroma.sqlite3` et sous-dossiers | Base Chroma (textes, métadonnées, index HNSW) |

L'index BM25 n'est **pas persisté**.

---

## 6. Flux principaux

### 6.1 Indexation
`site/ → hash → (inchangé : ignoré) | (changé : suppression par source → extraction → découpage → embeddings → insertion) → nettoyage des fichiers supprimés → manifeste`

### 6.2 Question
`question → embedding → top 30 vectoriel ∥ top 30 BM25 → RRF → [reranker] → k extraits → prompt → llm.complete → réponse + sources`

### 6.3 Évaluation
`feuille Évaluation → search(k=20) par question → rang de l'URL attendue → recall@k → classeur de résultats`

---

## 7. Configuration

| Variable | Rôle | Défaut |
|---|---|---|
| `LLM_PROVIDER` | `openai` ou `anthropic` | `openai` |
| `LLM_MODEL` | Nom du modèle | **obligatoire** |
| `LLM_API_KEY` | Clé API (sinon variable propre au SDK) | — |
| `LLM_BASE_URL` | URL d'une API compatible OpenAI | — |
| `RAG_DB` | Dossier de l'index | `db` (relatif au répertoire courant) |
| `RAG_EMBED_MODEL` | Modèle d'embeddings | `BAAI/bge-m3` |
| `RAG_RERANK_MODEL` | Modèle de reranking | `BAAI/bge-reranker-v2-m3` |
| `RAG_QUERY_PREFIX` / `RAG_DOC_PREFIX` | Préfixes ajoutés aux questions / aux documents avant l'embedding | automatiques pour e5, vides sinon |
| `RAG_MIN_SIM` | Seuil de refus (similarité cosinus du meilleur extrait, sans reranker) | `0.30` |
| `RAG_MIN_RERANK` | Seuil de refus (score du reranker, 0 à 1) | `0.01` |
| `RAG_MAX_PER_SOURCE` | Extraits max par source (0 = sans plafond) | `3` |
| `RAG_STEM_LANG` | Langue du lemmatiseur BM25 (`none` pour désactiver) | `french` |
| `HF_HOME` | Cache des modèles Hugging Face | défaut HF (`/data/hf` en Docker) |

Les variables sont lues dans l'environnement ou dans `.env` (`python-dotenv`).

---

## 8. Décisions de conception

| # | Décision | Alternatives écartées | Raison |
|---|---|---|---|
| D1 | Indexer le **site construit** | Sources Markdown | Reflète ce que voient les lecteurs ; URLs fiables ; inclut les pages générées |
| D2 | Découpage **par section** avec préfixe de titres | Taille fixe | Chunks cohérents ; le préfixe améliore la recherche |
| D3 | Recherche **hybride** + RRF | Vecteurs seuls | Meilleure sur noms propres, sigles et références |
| D4 | Chroma **sans serveur** | Qdrant, pgvector | Volume faible, déploiement trivial |
| D5 | Embeddings **locaux** | API d'embeddings | Confidentialité, coût nul, bon niveau en français |
| D6 | Couche `llm.py` à **deux implémentations** | SDK unique, LiteLLM | Peu de dépendances ; l'API compatible OpenAI couvre la plupart des fournisseurs et les modèles locaux |
| D7 | **Pas de modèle par défaut** | Modèle d'un fournisseur | N1 ; évite un choix implicite |
| D8 | Fichiers exclus **conservés** dans l'index | Suppression à l'exclusion | Évite une perte accidentelle lors d'une relance partielle ; `--full` pour purger |
| D9 | `pymupdf4llm<2` | Version 2.x | La 2.0 est un paquet vide |
| D10 | Images **optionnelles** | Toujours décrites | Coût et dépendance à un LLM multimodal |
| D11 | Hachage SHA-256 par fichier | Date de modification | Fiable après un `jekyll build` qui régénère les dates |
| D12 | **Refus avant le LLM**, sur un seuil de score | Laisser le LLM décider seul | Moins d'hallucinations, économie d'appels ; le seuil se calibre avec `eval.py` |
| D13 | Lemmatiseur **Snowball** + mots vides | Mots entiers ; modèle linguistique lourd (spaCy) | Petit, pur Python, sans modèle à télécharger ; gain net sur les pluriels et dérivés |
| D14 | Modèle d'embeddings noté dans `index_meta.json` | Métadonnées de la collection Chroma | Indépendant des limites de Chroma (métadonnées figées à la création) ; lisible et réparable à la main |
| D15 | Dédoublonnage par **Jaccard** des mots, puis plafond par source avec complément | MMR sur les vecteurs | Pas de calcul vectoriel supplémentaire ; comportement prévisible et testable |
| D16 | Évaluation à plusieurs configurations (`--compare`) | Une seule configuration | Permet de prouver l'apport de chaque brique avant de la garder |

---

## 9. Sécurité et confidentialité

- **Secrets** : uniquement via variables d'environnement ou `.env` (exclu de Git et de l'image Docker).
- **Données sortantes** : vers le LLM configuré uniquement — extraits d'une question ; images si `--images`. Avec un LLM local (Ollama), aucune donnée ne quitte la machine.
- **Contenu non fiable** : les pages et PDF sont des données ; le prompt système impose de répondre à partir des extraits seulement. Une page malveillante contenant des instructions peut tenter d'influencer le LLM : à considérer si le site comporte du contenu tiers.
- **Docker** : exécution en utilisateur non-root, site monté en **lecture seule**, index dans un volume dédié.

---

## 10. Performance et dimensionnement

- Volume cible : ~45 Mo → quelques milliers de chunks ; base de quelques dizaines de Mo (≈ 4 Ko de vecteur par chunk, plus le texte).
- **Goulots d'indexation** : (1) extraction PDF avec `pymupdf4llm` (analyse de mise en page, OCR éventuel) → `--fast-pdf` ; (2) calcul des embeddings `bge-m3` sur CPU (plusieurs minutes à dizaines de minutes) → GPU ou `RAG_EMBED_MODEL` plus léger.
- **Requête** : le premier appel charge les modèles et construit l'index BM25 ; les suivants sont rapides en mode interactif. Le reranker ajoute de la latence.
- L'indexation est **incrémentale** : seules les modifications sont retraitées.

---

## 11. Stratégie de test et critères d'acceptation

| Niveau | Méthode |
|---|---|
| Syntaxe | `python -m py_compile *.py` |
| Bout en bout (sans gros modèle) | Mini-site (2 HTML + 1 PDF) avec faux encodeur déterministe : vérifier nombre de chunks, URLs `#page=N`, cas dossier inexistant, dossier sans HTML, `--no-pdf`, `--exclude`, relance incrémentale |
| LLM | Faux serveur compatible OpenAI (texte, image, `LLM_MODEL` manquant) |
| Qualité de recherche | `eval.py` sur ≥ 30 questions réelles ; **cible indicative : recall@5 ≥ 80 %** à ajuster selon le site |
| Qualité de génération | Revue manuelle : citations exactes, refus de répondre hors contexte |

Critères d'acceptation : indexation complète sans erreur sur le site réel ; relance sans modification = 0 chunk retraité ; réponses citant des URLs valides ; changement de `LLM_PROVIDER`/`LLM_MODEL` sans modification du code.

---

## 12. Déploiement

- **Local** : venv Python 3.11/3.12, `pip install -r requirements.txt`, `.env`.
- **Docker** : image `python:3.12-slim`, PyTorch CPU, utilisateur non-root (UID/GID configurables), volume `rag_data` sur `/data` (index + cache Hugging Face), site monté en lecture seule sur `/site`, `ENTRYPOINT ["python"]`. Options de build : `EXTRA_PIP` (ex. `anthropic`), `PRELOAD_MODEL=1` (modèle embarqué).
- **Non vérifié** : la construction de l'image n'a pas été exécutée dans l'environnement de rédaction (pas de démon Docker).

---

## 13. Limites connues et évolutions possibles

| Limite | Évolution possible |
|---|---|
| Pas d'OCR (PDF scannés) | Étape OCR (Tesseract, `ocrmypdf` ou modèle de vision) |
| Manifeste écrit en fin de traitement | Écriture incrémentale par fichier |
| Changer `--base-url` exige `--full` | Stocker le chemin relatif et composer l'URL à la requête |
| Cache BM25 basé sur le nombre de chunks seulement | Empreinte de contenu |
| Seuils de refus par défaut non calibrés sur le site réel (modèles non disponibles à la rédaction) | T090 : renseigner des questions `HORS-SUJET`, lancer `eval.py`, fixer `RAG_MIN_SIM` / `RAG_MIN_RERANK` |
| Le score du reranker est supposé être une sigmoïde (0 à 1) ; non vérifié avec le vrai modèle | Vérifier à la calibration ; adapter la grille si les scores sont des logits |
| BM25 reconstruit à chaque processus | Persistance de l'index lexical |
| CLI seule | API FastAPI + widget de chat hébergé à part (le site étant statique) |
| Pas de mémoire de conversation | Reformulation de question avec historique |
| Voie Anthropic non testée avec un appel réel | Test d'intégration optionnel avec clé de test |
| Tests automatisés avec faux encodeur lexical et faux reranker (aucun vrai modèle) | Quelques tests d'intégration marqués « lents » avec `bge-m3` réel |

---

## 14. Glossaire

- **RAG** : génération augmentée par récupération — le LLM répond à partir d'extraits retrouvés dans une base.
- **Chunk** : fragment de texte indexé (≈ une section ou un morceau de section).
- **Embedding** : vecteur numérique représentant le sens d'un texte.
- **BM25** : algorithme de recherche par mots-clés.
- **RRF** : fusion de classements par somme des inverses des rangs.
- **Reranker** : modèle qui réordonne finement les meilleurs candidats.
- **recall@k** : part des questions dont la bonne page figure dans les k premiers résultats.
