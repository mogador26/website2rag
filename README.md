# RAG pour site web statique (HTML + PDF + Markdown + texte + images)

Idées retenues:
 - la mutiplication des sites web ne permet pas à un utilisateur de retrouver des éléments d'informations qui pourtant existent bien
 - considérer le site web comme une base documentaire
 - permettre à un utiisateur de consulter depuis son assistant IA, son compagnon IA, Néko (chat en japonais) l'ensemble des bases de connaissances
 - cas : 
   - support utilisateur : interrogation d'un référentiel de cartographie applicative couplé à la base de connaissance d'un support applicatif (ou chaine de soutien utilisateur)
 
Indexe un dossier de site construit (`public/`) : fichiers `.html`, `.pdf`, `.md`, `.txt` et, en option, images.
Répond ensuite aux questions en français, avec citations des pages et des PDF (`#page=N`).

**Robustesse** : un fichier absent (lien symbolique cassé, supprimé en cours de route), illisible ou corrompu est
signalé puis ignoré ; l'indexation continue et un récapitulatif des fichiers ignorés est affiché à la fin.

## Installation

```bash
python3 -m venv venv
source venv/bin/activate            # Windows : venv\Scripts\activate
python -m pip install -r requirements.txt
cp .env.example .env                # puis choisir et renseigner le fournisseur de LLM
```

Python 3.11 ou 3.12 recommandé. Le premier lancement télécharge le modèle
d'embeddings `BAAI/bge-m3` (~2 Go).

> `pymupdf4llm` doit rester en version `<2` : la 2.0 est un paquet vide.

## Choix du LLM

Seule la génération des réponses (et la description des images avec `--images`) utilise un LLM ;
les embeddings et le reranker tournent en local. Le LLM se règle dans `.env` :

| `LLM_PROVIDER` | Services couverts | Variables |
|---|---|---|
| `openai` (défaut) | OpenAI, **Ollama / LM Studio / vLLM (local)**, Mistral, Groq, OpenRouter, Azure... | `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL` |
| `anthropic` | API Anthropic (installer `pip install anthropic`) | `LLM_MODEL`, `LLM_API_KEY` |

`LLM_MODEL` est obligatoire : aucun modèle n'est imposé par défaut. Exemples dans `.env.example`.
Pour un autre fournisseur, ajouter une fonction dans `llm.py` et l'enregistrer dans `PROVIDERS`.

## Utilisation

```bash
# 1. Indexer (HTML + PDF). Relancer après chaque build : seuls les fichiers modifiés sont retraités.
python index.py public --base-url https://monsite.fr

#    Avec description des images par le LLM configuré (multimodal requis, résultats mis en cache) :
python index.py public --base-url https://monsite.fr --images

#    Exclure des contenus (voir « Exclusions » plus bas) :
python index.py public --base-url https://monsite.fr --no-pdf
python index.py public --base-url https://monsite.fr --exclude 'docs/*' --exclude 'archives/*'

#    Extraction PDF rapide (texte brut, sans analyse de mise en page ni OCR) :
python index.py public --base-url https://monsite.fr --fast-pdf

#    Tout réindexer :
python index.py public --base-url https://monsite.fr --full

# 2. Poser une question (mode interactif si aucune question)
python ask.py "Quels sont les tarifs ?"
python ask.py "..." --rerank        # reranker : plus précis, plus lent

# 3. Évaluer la recherche avec le classeur Excel (feuille « Évaluation »)
python eval.py rag_site_statique.xlsx
python eval.py rag_site_statique.xlsx --compare   # compare vecteurs / mots-clés / hybride / reranker
```

## Qualité de la recherche

| Fonction | Comportement | Réglage |
|---|---|---|
| **Refus de répondre** | Si le meilleur extrait est peu pertinent, `ask.py` n'appelle pas le LLM : il répond qu'il n'a rien trouvé et propose les pages les plus proches. | `RAG_MIN_SIM` (0,30, sans reranker), `RAG_MIN_RERANK` (0,01, avec `--rerank`), options `--min-sim`, `--min-rerank`. `--debug` affiche les scores. |
| **Mots-clés en français** | Lemmatisation (« adhérent » = « adhérents »), mots vides retirés, accents ignorés. Aucune réindexation nécessaire. | `RAG_STEM_LANG=none` pour désactiver |
| **Garde-fou du modèle** | `db/index_meta.json` mémorise le modèle d'embeddings. S'il change, la recherche et l'indexation s'arrêtent avec un message : relancer `index.py --full`. | — |
| **Préfixes e5** | `query: ` / `passage: ` ajoutés automatiquement pour les modèles `*e5*`. | `RAG_QUERY_PREFIX`, `RAG_DOC_PREFIX` |
| **Sans doublon, varié** | Extraits identiques ou quasi identiques écartés ; au plus 3 extraits par page ou PDF (complété si besoin). | `RAG_MAX_PER_SOURCE` (0 = sans plafond), `--max-per-source` |

**Les seuils par défaut ne sont pas calibrés sur votre site.** Pour les régler :
1. Dans la feuille « Évaluation » (ou un CSV `question;attendu`), ajoutez des questions dont la réponse n'est pas sur le site, avec `HORS-SUJET` en colonne B.
2. Lancez `python eval.py rag_site_statique.xlsx` (puis avec `--rerank`). Le tableau de calibrage indique, pour chaque seuil, la part de questions pertinentes refusées à tort et de hors-sujet refusés à raison, et le seuil le plus strict sans faux refus.
3. Reportez la valeur dans `.env` (`RAG_MIN_SIM` ou `RAG_MIN_RERANK`).

`eval.py` affiche aussi recall@1/3/5/10, le MRR et les questions échouées (avec ce qui est remonté à la place).
`--csv detail.csv` exporte le détail, `--min-recall 0.8` renvoie le code 1 si le recall@k est inférieur (utile en CI).

**Tests** : `python -m pip install -r requirements-dev.txt && python -m pytest -q`. Ils utilisent un faux encodeur et vérifient
la mécanique, pas la qualité réelle : mesurez celle-ci avec `eval.py`.

## Docker

```bash
cp .env.example .env                 # configurer le LLM (voir plus haut)
# placer le site construit dans ./public (ou adapter le volume dans docker-compose.yml)

docker compose build
docker compose run --rm rag index.py /site --base-url https://monsite.fr --fast-pdf
docker compose run --rm rag ask.py "Quels sont les tarifs ?"
docker compose run --rm rag ask.py          # mode interactif
```

- L'index et le cache des modèles sont dans le volume Docker `rag_data` (monté sur `/data`) : ils survivent aux conteneurs.
  Pour repartir de zéro : `docker compose down -v`.
- Le premier lancement télécharge `bge-m3` (~2 Go) dans ce volume ; `--build-arg PRELOAD_MODEL=1` l'embarque dans l'image.
- Image en PyTorch CPU. Avec **Ollama sur la machine hôte**, utiliser `LLM_BASE_URL=http://host.docker.internal:11434/v1`.
- Pour `eval.py`, monter le classeur : `docker compose run --rm -v "$PWD/rag_site_statique.xlsx:/app/rag_site_statique.xlsx" rag eval.py rag_site_statique.xlsx`.
- Pour Anthropic : `EXTRA_PIP: anthropic` dans la section `build.args` du compose.

## Options d'indexation

| Option | Effet |
|---|---|
| `--no-pdf` | ignore tous les PDF |
| `--no-md` | ignore les fichiers Markdown (`.md`) |
| `--no-txt` | ignore les fichiers texte (`.txt`) |
| `--images` | décrit les images avec le LLM configuré (désactivé par défaut) |
| `--no-images` | n'indexe pas les images (l'emporte sur `--images`) |
| `--exclude MOTIF` | ignore les fichiers dont le chemin relatif correspond au motif (ex. `'docs/*'`, `'*.pdf'`) ; répétable |
| `--fast-pdf` | extraction PDF rapide, sans mise en page ni OCR |
| `--full` | réindexe tout depuis zéro |

**Fichiers `.md` et `.txt`** : pour un `.md`, l'en-tête YAML est retiré et le titre vient de `title`
(sinon du premier `# `, sinon du nom de fichier). Un `.txt` est découpé par paragraphes et titré par son nom de fichier.
Ils sont cités par l'URL du fichier lui-même. Les balises Liquid (`{% ... %}`) ne sont pas interprétées.
Écarter les fichiers utilitaires avec `--exclude 'robots.txt'`. Les dossiers `.git`, `node_modules`, `__pycache__`,
`venv`, `.venv` (et tout dossier contenant `pyvenv.cfg`) ne sont jamais parcourus.

**Fichiers défaillants** : en cas d'erreur sur un fichier, son ancienne version indexée est conservée (ou, si l'échec
survient en cours de remplacement, ses fragments sont retirés pour ne laisser aucun état partiel) et il est retenté à la
prochaine exécution. Les erreurs globales (dossier introuvable, dépendance manquante, LLM mal configuré) arrêtent toujours le programme.

**Exclusions** : un fichier exclu n'est pas traité, mais s'il était déjà indexé il reste dans l'index.
Pour retirer des contenus déjà indexés, relancer avec `--full` et les mêmes exclusions.

## Fichiers

| Fichier | Rôle |
|---|---|
| `index.py` | Extraction HTML/PDF/images, découpage par section, embeddings, stockage Chroma (`db/`) |
| `common.py` | Embeddings, base vectorielle, recherche hybride (vecteurs + BM25, fusion RRF), reranker |
| `llm.py` | Accès au LLM indépendant du fournisseur (API compatible OpenAI ou Anthropic) |
| `ask.py` | Question → recherche → réponse du LLM configuré, avec sources |
| `AGENTS.md` | Consignes pour les agents de code et contributeurs |
| `specs/constitution.md`, `specs/001-rag-site-statique/` | Spec Driven Development : principes, `spec.md` (quoi), `plan.md` (comment), `tasks.md` (tâches) |
| `Dockerfile`, `docker-compose.yml` | Exécution en conteneur |
| `eval.py` | Évalue la recherche : rang, recall@k, MRR, échecs, refus, calibrage, comparaison de configurations |
| `tests/` | Suite `pytest` |
| `rag_site_statique.xlsx` | Architecture, plan de travail, inventaire, jeu d'évaluation, pièges |

## Limites connues

- Pas d'OCR : les pages PDF sans texte (scans) sont signalées mais non indexées.
- Les liens cités dépendent de `--base-url` : à adapter si le site est servi dans un sous-dossier (`baseurl` Jekyll).
- Pour tester la recherche seule, sans clé API :
  `python -c "from common import search; [print(h['meta']['url'], h['text'][:200]) for h in search('ma question', k=5)]"`
