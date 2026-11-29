---
id: memory
title: Utiliser la mémoire des transformations
description: Conserver recettes et preuves en distinguant conformité et gains de performances.
section: Expériences
parent: desktop
order: 14
sourceRevision: 1
previous: functions
next: assistant
---

## Recettes et observations {#recipes}

La mémoire locale conserve des recettes réutilisables et les preuves de leurs applications. Les opérations de candidat/proposition enregistrent automatiquement leurs résultats. Un objet `transformation` explicite fournit clé immuable, titre, stratégie, recette, préconditions et portée. Sans lui, une entrée `observed-*` garde la description fournie ou le patch exact ; l’application ne déduit pas que deux modifications constituent la même recette.

Réutilisez une clé seulement pour une définition strictement identique. Une nouvelle approximation, précondition ou opération demande une nouvelle clé. Les stratégies comprennent `loop_unroll`, `texture_fetch_reduction`, `branch_restructuring`, `uniform_specialization`, `precision_reduction`, `math_approximation` et `manual`. Réduire la précision demande une autorisation ; approximer demande une tolérance non nulle. Les préconditions restent à vérifier.

## Récupérer et consulter les preuves {#evidence}

`memory_record` peut importer une variante existante autre que l’original, y compris des résultats de délai/annulation conservés, si sources, entrées et artefacts immuables correspondent encore. Il ne répète pas d’essai GPU. Si l’écriture mémoire a échoué après un essai, l’historique de l’expérience reste disponible pour réessayer.

La mémoire conserve identités des sources/artefacts, configurations et résultats. Une validation hôte limitée à la conformité reste distincte d’un gain mesuré stable. Les configurations GPU/pilote/backend/scène différentes ne sont pas fusionnées en score universel. `prepare` et `unreal_prepare` fournissent aux agents des indices pertinents de taille bornée.

## Stockage et export {#storage}

Dans un checkout, le dossier par défaut est `data/transformation-memory` ; une copie installée utilise son dossier de données utilisateur. Remplacez-le par `CYSF_MEMORY_DIR`, `--memory-dir` ou `memory_dir` du SDK. Il reste hors des workspaces MCP temporaires. `memory.json` et les preuves référencées font autorité ; `memory.index.sqlite3` est un index dérivé reconstruisible. Des écritures concurrentes peuvent renvoyer `Busy` ; réessayez après la fin de l’autre écriture.

Utilisez les opérations mémoire exposées par `list-operations` et `describe-operation` pour rechercher et exporter un dataset. Aucun modèle entraîné n’est fourni et cette mémoire n’entraîne ni ne transmet de données par elle-même.
