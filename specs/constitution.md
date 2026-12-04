# Constitution du projet

Principes non négociables du projet RAG pour site statique. Toute spécification, tout plan et toute
tâche doivent les respecter ; une dérogation doit être justifiée dans le plan concerné.

## I. Indépendance du fournisseur de LLM
Tout appel au LLM passe par `llm.complete()`. Aucun fournisseur ni nom de modèle n'est codé en dur ;
`LLM_MODEL` est obligatoire. Changer de fournisseur ne doit demander aucune modification du code.
Les SDK de fournisseurs sont importés paresseusement et restent optionnels.

## II. Local et sans serveur
Embeddings, reranking et stockage vectoriel fonctionnent en local, sans service à administrer.
Seul le LLM configuré peut recevoir des données hors de la machine, et uniquement les extraits d'une
question (et les images si l'utilisateur active `--images`).

## III. Réponses fondées et citées
Le système répond uniquement à partir des extraits retrouvés, cite ses sources (URL, page de PDF)
et dit clairement quand l'information est absente. Il n'invente pas.

## IV. Échec explicite
Une erreur de configuration, de chemin ou de dépendance arrête le programme avec un message clair
en français. Un résultat vide silencieux est un défaut.

## V. Index reproductible et incrémental
L'index se reconstruit intégralement (`--full`) à partir du site. Une relance ne retraite que ce qui a changé
(hachage de contenu). Tout changement qui rend l'index existant incompatible (modèle d'embeddings,
format des chunks) est documenté et impose un `--full`.

## VI. Spécification d'abord
Le comportement attendu est décrit dans `specs/` (spec → plan → tâches) avant d'être codé.
Une évolution commence par la modification de la spécification ; le code et les tests la suivent.

## VII. Simplicité
Peu de dépendances, un fichier par responsabilité, pas d'abstraction sans besoin avéré.
Ne pas ajouter de service obligatoire (base de données, file de messages, API distante).

## Gouvernance
Cette constitution prime sur les autres documents. Elle se modifie par une évolution explicite de ce
fichier, accompagnée de la mise à jour des spécifications concernées.
