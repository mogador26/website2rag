# Spécification — RAG pour site statique Jekyll

| | |
|---|---|
| Fonctionnalité | `001-rag-site-statique` |
| Statut | Implémentée ; évolutions listées dans [`tasks.md`](tasks.md) |
| Portée de ce document | **Quoi** et **pourquoi**. Le **comment** est dans [`plan.md`](plan.md). |

Légende : `[NEEDS CLARIFICATION]` = décision à prendre avant implémentation.

---

## 1. Contexte et problème

Un site statique Jekyll (≈ 45 Mo : pages HTML, nombreux PDF, images, contenu en français) est difficile à explorer :
l'information est dispersée entre pages et documents PDF, et la recherche par mots-clés rate les reformulations.
On veut poser des questions en langage naturel et obtenir une réponse **vérifiable**, c'est-à-dire accompagnée des pages
ou PDF (avec numéro de page) d'où elle provient.

## 2. Utilisateurs

| Rôle | Besoin |
|---|---|
| **Lecteur / interrogateur** | Poser une question en français et obtenir une réponse sourcée |
| **Mainteneur du site** | Réindexer après chaque build sans tout recalculer ; exclure des contenus ; mesurer la qualité |
| **Intégrateur / DevOps** | Déployer en conteneur ; choisir le LLM (cloud ou local) sans toucher au code |

## 3. Histoires utilisateur

### US1 — Poser une question et obtenir une réponse sourcée (P1)
*En tant que lecteur, je veux poser une question en français pour obtenir une réponse fondée sur le contenu du site, avec ses sources.*

**Scénarios d'acceptation**
- **AS1.1** — *Étant donné* un site indexé contenant « Le tarif annuel est de 120 euros », *quand* je demande « Quel est le tarif annuel ? », *alors* la réponse mentionne 120 euros et cite au moins une source dont l'URL pointe vers la page concernée.
- **AS1.2** — *Étant donné* une question dont la réponse n'est pas dans le site, *quand* je la pose, *alors* la réponse indique clairement que l'information est absente, sans inventer.
- **AS1.3** — *Étant donné* une réponse tirée d'un PDF, *quand* elle est affichée, *alors* la source contient l'ancre `#page=N` de la page d'origine.
- **AS1.4** — *Quand* je lance `ask.py` sans question, *alors* un mode interactif me permet d'enchaîner les questions jusqu'à une saisie vide.

### US2 — Indexer et maintenir l'index (P1)
*En tant que mainteneur, je veux indexer le site construit et ne retraiter que ce qui change.*

- **AS2.1** — *Étant donné* un dossier de site valide, *quand* je lance l'indexation, *alors* les pages HTML (contenu principal seulement : ni menu, ni pied de page) et les PDF (page par page) sont indexés, et un récapitulatif chiffré est affiché.
- **AS2.2** — *Étant donné* un site déjà indexé et inchangé, *quand* je relance l'indexation, *alors* aucun fichier n'est retraité.
- **AS2.3** — *Quand* un fichier est modifié, *alors* seuls ses anciens fragments sont remplacés ; *quand* un fichier est supprimé du site, *alors* ses fragments disparaissent de l'index.
- **AS2.4** — *Quand* je lance avec `--full`, *alors* l'index est reconstruit entièrement, sans doublons.
- **AS2.5** — *Pendant* l'indexation, *alors* chaque fichier traité est affiché avec le temps écoulé, le nombre de pages extraites et de fragments calculés.

### US3 — Contrôler ce qui est indexé (P2)
*En tant que mainteneur, je veux exclure des contenus depuis la ligne de commande.*

- **AS3.1** — `--no-pdf` : aucun PDF n'est traité.
- **AS3.2** — `--exclude 'dossier/*'` (répétable) : les fichiers dont le chemin relatif correspond au motif ne sont pas traités.
- **AS3.3** — Les images ne sont décrites que si `--images` est passé ; `--no-images` l'emporte sur `--images`.
- **AS3.4** — Un fichier exclu déjà indexé **reste** dans l'index tant qu'on ne relance pas avec `--full`.
- **AS3.5** — `--fast-pdf` extrait le texte brut des PDF, sans analyse de mise en page ni OCR.

### US4 — Choisir le LLM sans modifier le code (P1)
*En tant qu'intégrateur, je veux changer de fournisseur de LLM par configuration.*

- **AS4.1** — Avec `LLM_PROVIDER=openai` et `LLM_BASE_URL`, le système fonctionne avec tout service compatible (dont un modèle local).
- **AS4.2** — Avec `LLM_PROVIDER=anthropic`, le système fonctionne avec l'API Anthropic.
- **AS4.3** — Si `LLM_MODEL` est absent, le programme s'arrête avec un message expliquant quelles variables renseigner.
- **AS4.4** — Si `LLM_PROVIDER` est inconnu, le message liste les valeurs possibles.

### US5 — Mesurer la qualité de la recherche (P2)
*En tant que mainteneur, je veux savoir si les bonnes pages remontent.*

- **AS5.1** — *Étant donné* un classeur dont la feuille « Évaluation » contient des questions et l'URL (ou un fragment) attendue, *quand* je lance `eval.py`, *alors* le rang obtenu est écrit pour chaque question (0 si absente des 20 premiers) et le recall@k est affiché.
- **AS5.2** — Le résultat est écrit dans un **nouveau** classeur ; l'original n'est pas modifié.

### US6 — Exécuter en conteneur (P3)
- **AS6.1** — *Quand* je construis l'image et lance une indexation avec le site monté en lecture seule, *alors* l'index persiste dans un volume entre deux exécutions.
- **AS6.2** — Le conteneur s'exécute sans privilèges root.

### US9 — Des réponses fiables : refuser quand il n'y a rien de pertinent (P1)
*En tant que lecteur, je préfère un « je n'ai rien trouvé » à une réponse inventée à partir d'extraits sans rapport.*

- **AS9.1** — *Étant donné* une question dont le meilleur extrait est sous le seuil de pertinence, *quand* je la pose à `ask.py`, *alors* le LLM n'est **pas appelé**, un message indique qu'aucune information pertinente n'a été trouvée, et les pages les plus proches sont proposées.
- **AS9.2** — Le seuil porte sur la similarité cosinus du meilleur extrait (`RAG_MIN_SIM`) ; avec `--rerank`, sur le score du reranker (`RAG_MIN_RERANK`). Chaque seuil est surchargeable en ligne de commande. Sans signal de pertinence (recherche par mots-clés seule), on ne refuse pas.
- **AS9.3** — `--debug` affiche les scores de chaque extrait et la raison du refus ou de l'acceptation.

### US10 — Une recherche qui comprend la morphologie du français (P1)
- **AS10.1** — *Étant donné* une page contenant « adhérents », *quand* je cherche « adhérent » (ou l'inverse), *alors* la recherche par mots-clés la retrouve (singulier/pluriel, accents, dérivés réguliers).
- **AS10.2** — Les mots vides français (« les », « de », « sont »…) ne contribuent pas au score ; les nombres sont conservés.
- **AS10.3** — La lemmatisation est désactivable (`RAG_STEM_LANG=none`) et ne demande **aucune réindexation** (l'index lexical est reconstruit en mémoire).

### US11 — Ne pas mélanger des index incompatibles (P1)
- **AS11.1** — L'indexation enregistre le modèle d'embeddings et le préfixe de documents dans `index_meta.json`.
- **AS11.2** — *Quand* `RAG_EMBED_MODEL` (ou le préfixe) diffère de l'index, *alors* la recherche **et** l'indexation incrémentale s'arrêtent avec un message qui indique les deux modèles et la marche à suivre ; `index.py --full` reconstruit et réenregistre.
- **AS11.3** — Un index créé avant l'existence de ce garde-fou fonctionne, avec un avertissement unique ; le prochain `index.py` enregistre le modèle courant.
- **AS11.4** — Les modèles de type e5 reçoivent automatiquement les préfixes `query: ` (questions) et `passage: ` (documents) ; `RAG_QUERY_PREFIX` et `RAG_DOC_PREFIX` permettent de les fixer, y compris vides.

### US12 — Des extraits variés, sans doublon (P1)
- **AS12.1** — Deux extraits dont le texte est identique ou quasi identique (similarité de Jaccard des mots ≥ 0,9, titre de contexte exclu) n'apparaissent qu'une fois ; le mieux classé est gardé.
- **AS12.2** — Au plus `RAG_MAX_PER_SOURCE` extraits (3 par défaut, 0 = sans plafond) viennent de la même source ; si cela laisse moins de `k` résultats, on complète avec les extraits écartés.

### US13 — Mesurer pour améliorer (P1)
- **AS13.1** — `eval.py` affiche recall@1, @3, @5, @10 et le MRR.
- **AS13.2** — Il liste les questions échouées avec la page attendue, le rang obtenu et les trois premières pages remontées.
- **AS13.3** — Une question marquée `HORS-SUJET` en colonne B (ou dans le CSV) mesure le refus de répondre : « faux refus » (questions pertinentes refusées) et « refus corrects » (hors-sujet refusés), et déclenche un tableau de calibrage du seuil avec le seuil le plus strict sans faux refus.
- **AS13.4** — `--compare` met côte à côte : vecteurs seuls, mots-clés seuls, hybride sans plafond, hybride (défaut), hybride + reranker.
- **AS13.5** — `--csv` exporte le détail par question et par configuration ; `--min-recall X` termine avec le code 1 si le recall@k courant est inférieur à X (intégration continue). Les questions pertinentes se lisent aussi dans un CSV.

### US7 — Indexer aussi les fichiers `.md` et `.txt` (P1)
*En tant que mainteneur, je veux que les documents Markdown et texte du dossier soient indexés comme les pages et les PDF.*

- **AS7.1** — *Étant donné* un fichier `.md` avec un en-tête YAML Jekyll (`---` … `---`), *quand* je l'indexe, *alors* l'en-tête n'est pas indexé, le titre du document est le `title` de l'en-tête (sinon le premier titre `#`, sinon le nom du fichier), et le contenu est découpé par section.
- **AS7.2** — *Étant donné* un fichier `.txt`, *quand* je l'indexe, *alors* son contenu est découpé par paragraphes, son titre est le nom du fichier, et une ligne commençant par `#` n'est **pas** traitée comme un titre.
- **AS7.3** — *Étant donné* un fichier encodé en Windows-1252 (accents), *quand* je l'indexe, *alors* les accents sont correctement conservés ; un fichier vide ne produit aucun fragment et aucune erreur.
- **AS7.4** — Les sources citées pour ces fichiers portent le type `md` ou `txt` et l'URL du fichier lui-même.
- **AS7.5** — `--no-md` et `--no-txt` désactivent respectivement chaque format ; `--exclude` s'applique aussi (ex. `--exclude 'robots.txt'`).
- **AS7.6** — Les dossiers `.git`, `node_modules`, `__pycache__`, `venv`, `.venv` et tout dossier contenant un `pyvenv.cfg` ne sont **jamais parcourus** : leurs `.md`/`.txt` (licences, README de dépendances) ne polluent pas l'index.

### US8 — Ne pas s'interrompre quand un fichier est absent ou défaillant (P1)
*En tant que mainteneur, je veux qu'un fichier absent, illisible ou corrompu ne bloque pas l'indexation des autres.*

- **AS8.1** — *Étant donné* un lien symbolique cassé ou un fichier supprimé pendant l'indexation, *quand* je lance l'indexation, *alors* un avertissement nomme le fichier et la cause (« fichier introuvable »), et tous les autres fichiers sont indexés.
- **AS8.2** — *Étant donné* un PDF corrompu (ou toute erreur d'extraction ou de calcul sur un fichier), *alors* le fichier est signalé et ignoré, sans arrêt du traitement.
- **AS8.3** — *Étant donné* un fichier **déjà indexé** qui devient illisible, *quand* je relance l'indexation, *alors* sa version précédente reste dans l'index ; si l'échec survient après suppression de ses anciens fragments, aucun fragment partiel ne subsiste.
- **AS8.4** — *À la fin*, un récapitulatif liste les fichiers ignorés avec leur cause (20 premiers, puis le nombre restant) et les images référencées par les pages mais introuvables (10 premières).
- **AS8.5** — *Étant donné* qu'une image est introuvable ou que sa description par le LLM échoue, *alors* l'indexation continue ; la page qui la référence est indexée normalement.
- **AS8.6** — *Étant donné* un manifeste ou un cache d'images illisible, *alors* un avertissement s'affiche, le fichier est reconstruit, et l'indexation continue.
- **AS8.7** — *Étant donné* un dossier de site inexistant ou sans fichier exploitable, *alors* l'indexation s'arrête avec un message explicite **avant toute modification de l'index** (`--full` ne vide pas l'index sur une erreur de chemin).

## 4. Exigences fonctionnelles

| ID | Exigence | Stories |
|---|---|---|
| FR-001 | Le système DOIT indexer les fichiers `.html`, `.htm`, `.pdf`, `.md` et `.txt` d'un dossier, parcours récursif, liens symboliques suivis, hors dossiers techniques (`.git`, `node_modules`, `__pycache__`, `venv`, `.venv`, tout dossier avec `pyvenv.cfg`). | US2, US7 |
| FR-002 | Pour le HTML, le système DOIT indexer uniquement le contenu principal (`<main>`, sinon `<article>`, sinon `<body>` sans en-tête ni pied de page) et ignorer scripts, navigation, formulaires. | US2 |
| FR-003 | Le contenu DOIT être découpé par section (titres), chaque fragment portant le chemin de titres de sa section. | US1, US2 |
| FR-004 | Pour les PDF, le système DOIT conserver le numéro de page de chaque fragment et signaler les pages sans texte. | US1, US2 |
| FR-005 | Chaque fragment DOIT porter une URL citable, construite depuis `--base-url` (ancre `#page=N` pour les PDF). | US1 |
| FR-006 | L'indexation DOIT être incrémentale (empreinte de contenu par fichier) et idempotente. | US2 |
| FR-007 | La recherche DOIT combiner similarité sémantique et mots-clés, avec reranking optionnel (`--rerank`). | US1 |
| FR-008 | La réponse DOIT être rédigée en français, uniquement à partir des extraits retrouvés, avec citations `[n]` et liste des sources. | US1 |
| FR-009 | Si le contexte ne contient pas l'information, la réponse DOIT le dire explicitement. | US1 |
| FR-010 | Le système DOIT permettre d'exclure PDF, Markdown, texte, images et chemins par motif, en ligne de commande. | US3, US7 |
| FR-011 | Les images DOIVENT pouvoir être décrites par un LLM multimodal (option explicite), avec cache, en ignorant les images trop petites ou décoratives. | US3 |
| FR-012 | Tout appel au LLM DOIT passer par une interface unique indépendante du fournisseur ; aucun modèle par défaut. | US4 |
| FR-013 | Un dossier inexistant ou sans fichier exploitable DOIT provoquer un arrêt avec un message explicite. | US2 |
| FR-014 | Le système DOIT fournir un outil d'évaluation (recall@k) à partir d'un classeur de questions. | US5, US13 |
| FR-015 | Le système DOIT fournir une image Docker non-root avec index persistant. | US6 |
| FR-016 | Pour un `.md`, le système DOIT retirer l'en-tête YAML, déterminer le titre (en-tête, sinon premier `#`, sinon nom du fichier) et découper par section. | US7 |
| FR-017 | Pour un `.txt`, le système DOIT découper par paragraphes sous le titre « nom du fichier », sans interpréter `#` comme un titre. Les fichiers texte DOIVENT être lus en UTF-8, à défaut en Windows-1252. | US7 |
| FR-018 | Un fichier absent (lien cassé, supprimé en cours d'exécution), illisible, corrompu ou en erreur d'extraction ou d'embedding NE DOIT PAS interrompre l'indexation : il est signalé, ignoré, et listé dans le récapitulatif final. | US8 |
| FR-019 | En cas d'échec sur un fichier, l'index NE DOIT contenir aucun état partiel pour ce fichier : l'ancienne version est conservée si rien n'a été modifié, sinon ses fragments sont retirés et il sera retraité à la relance. | US8 |
| FR-020 | Les images référencées mais introuvables, et les échecs de description d'image, DOIVENT être signalés sans interrompre l'indexation. | US8 |
| FR-021 | Un manifeste ou un cache d'images illisible DOIT être reconstruit avec avertissement, sans arrêt. | US8 |
| FR-022 | Aucune modification de l'index ne DOIT avoir lieu avant la validation du dossier d'entrée (y compris le vidage de `--full`). | US8 |
| FR-023 | `ask.py` DOIT refuser de répondre, sans appeler le LLM, quand le meilleur extrait est sous le seuil de pertinence, et proposer les pages les plus proches. Seuils configurables (variables et options). | US9 |
| FR-024 | La recherche par mots-clés DOIT lemmatiser en français, retirer les mots vides, ignorer accents et casse, conserver les nombres ; désactivable. | US10 |
| FR-025 | Le système DOIT enregistrer le modèle d'embeddings (et le préfixe de documents) de l'index et DOIT refuser tout usage avec un modèle ou un préfixe différent, sauf reconstruction `--full`. | US11 |
| FR-026 | Les préfixes de requête et de document DOIVENT être appliqués selon le modèle (automatiques pour e5) et configurables. | US11 |
| FR-027 | Les résultats DOIVENT être dédoublonnés (texte identique ou quasi identique) et plafonnés par source avec complément. | US12 |
| FR-028 | L'outil d'évaluation DOIT fournir recall@k, MRR, la liste des échecs, la mesure du refus (questions HORS-SUJET), le calibrage des seuils, la comparaison de configurations, l'export CSV et un code de sortie utilisable en CI. | US13 |

## 5. Exigences non fonctionnelles

| ID | Exigence |
|---|---|
| NFR-001 | **Local** : embeddings, reranker, stockage et recherche s'exécutent sans service externe. |
| NFR-002 | **Confidentialité** : seuls les extraits d'une question (et, sur option, les images) quittent la machine, vers le LLM configuré. |
| NFR-003 | **Performance d'indexation** : l'indexation d'un site de ~45 Mo doit se terminer en un temps raisonnable sur CPU ; l'utilisateur doit voir la progression. Mode `--fast-pdf` disponible. |
| NFR-004 | **Reprise** : une indexation interrompue puis relancée ne produit ni doublon ni index corrompu. |
| NFR-005 | **Portabilité** : Python 3.11/3.12 ; Linux, macOS, Windows ; Docker. |
| NFR-006 | **Coût** : descriptions d'images mises en cache ; une image n'est décrite qu'une fois. |

## 6. Cas limites

- Dossier de site introuvable, vide, ou contenant uniquement des sources Markdown → arrêt explicite (FR-013).
- PDF scanné sans texte → pages signalées, aucun fragment créé.
- Page HTML sans `<main>` ni `<article>` → repli sur `<body>` sans en-tête/pied de page.
- Page très longue ou paragraphe géant → découpage en fragments de taille bornée.
- Même image affichée sur plusieurs pages → décrite et indexée une seule fois.
- Changement de `--base-url` ou du modèle d'embeddings après indexation → les données existantes sont obsolètes ; `--full` requis (documenté).
- Fichier exclu déjà indexé → conservé (AS3.4).
- Lien symbolique cassé, fichier supprimé pendant l'exécution, PDF corrompu, droit de lecture refusé → fichier signalé et ignoré (AS8.1–8.3).
- Image référencée par une page mais absente du disque → signalée, page indexée (AS8.5).
- `.md` ou `.txt` utilitaires du site (`robots.txt`, `sitemap.txt`, `LICENSE.txt`, `README.md`) → indexés comme les autres ; à écarter avec `--exclude` si indésirables.
- Fichier `.md` contenant des balises Liquid (`{% … %}`) → le contenu est indexé tel quel, sans interprétation.
- Fichier texte vide → aucun fragment, aucune erreur.
- **Cohérence avec la constitution (IV, échec explicite)** : une erreur de configuration globale (dossier, dépendance, LLM) arrête toujours le programme ; une erreur **limitée à un fichier** est signalée explicitement (jamais silencieuse), sans arrêter les autres.
- Index vide au moment d'une question → message invitant à lancer l'indexation d'abord.
- Contenu du site contenant des instructions adressées à un LLM → traité comme des données ; voir risque en §8.

## 7. Critères de réussite mesurables

| ID | Critère |
|---|---|
| SC-001 | Sur un jeu d'au moins 30 questions réelles, **recall@5 ≥ 80 %** `[NEEDS CLARIFICATION : seuil à confirmer avec le propriétaire du site]`. |
| SC-002 | Une relance d'indexation sans modification traite **0** fichier. |
| SC-006 | Sur un jeu contenant un lien cassé, un PDF corrompu et une image absente, l'indexation va à son terme (code de sortie 0), tous les autres fichiers sont indexés et le récapitulatif nomme chacun de ces trois problèmes. |
| SC-003 | 100 % des réponses obtenues sur le jeu d'évaluation citent au moins une URL présente dans l'index. |
| SC-004 | Passer d'un fournisseur de LLM à un autre ne nécessite **aucune modification de code**. |
| SC-005 | Les questions hors sujet du jeu d'évaluation (marquées `HORS-SUJET`) sont refusées : **refus corrects ≥ 90 %** avec **0 % de faux refus** (mesurés par `eval.py`) `[NEEDS CLARIFICATION : cibles à confirmer]`. Les seuils par défaut sont des points de départ prudents, **non calibrés sur le site réel** (T090). |

## 8. Hypothèses, risques et hors périmètre

**Hypothèses** : le site est fourni sous forme construite (HTML) ; le contenu est principalement en français ; le propriétaire dispose d'un LLM accessible (service ou local).

**Risques**
- Qualité d'extraction des PDF complexes (tableaux, colonnes) : à vérifier à l'œil sur un échantillon.
- Injection de prompt via du contenu tiers présent dans le site.
- Temps d'indexation élevé sur CPU avec un gros modèle d'embeddings.

**Hors périmètre** : OCR des PDF scannés ; interface web / API ; authentification et multi-utilisateurs ; mémoire de conversation ; rendu des gabarits Jekyll (Liquid, includes) dans les fichiers `.md` — ils sont indexés comme texte, et cités par l'URL du fichier source. `[NEEDS CLARIFICATION : l'OCR et l'API web sont-ils souhaités pour une version suivante ?]`
