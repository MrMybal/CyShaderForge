---
id: experiments
title: Explorer, reprendre et exporter les variantes
description: Conserver une référence fiable en créant des branches depuis les transformations intermédiaires utiles.
section: Expériences
parent: desktop
order: 11
sourceRevision: 1
previous: desktop
next: project-format
---

## Référence et branches {#history}

Une expérience fige sources, dépendances, tests et identité d’exécution. Gardez cette référence fixe. `prepare` assemble le contexte pour une stratégie ; `candidate` lit un fichier candidat complet, tandis que `propose` reçoit la proposition via l’interface d’opérations commune. Utilisez `--parent VARIANT_ID` pour explorer depuis une variante intermédiaire. L’historique conserve chaque parent, modification, décision de validation et mesure, y compris les tentatives infructueuses.

Choisissez les autorisations numériques du projet avant l’exécution. Changements de précision, approximations et changements de groupes doivent respecter les contraintes déclarées. Un contrôle textuel des tokens ne démontre pas l’équivalence mathématique ; les jeux d’entrée et validations spécialisées définissent la portée testée.

## Reprendre une expérience {#resume}

Ouvrez son dossier dans l’interface ou exécutez `inspect EXPERIMENT`. Continuez avec le même backend, le même périphérique et le contexte d’implémentation/compilateur conservé. Si les identités ou fichiers immuables diffèrent, créez une nouvelle expérience ou recapturez le contexte hôte au lieu de modifier les preuves sauvegardées. L’annulation conserve l’historique ; attendez l’arrêt du worker avant de reprendre.

## Exporter avant le nettoyage {#export}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

Source sélectionnée, includes, tests, mesures brutes, rapports et historique accompagnent le résultat. `checksums.json` vérifie l’intégrité du paquet. `integration-result.json` contient variante et parent, identités originale et proposée, chemins source/patch/rapport et métadonnées hôte.

Un patch est relatif au parent de la variante. Appliquer directement le dernier patch à l’original est incorrect pour une branche à plusieurs étapes. Un connecteur doit utiliser la source finale et le bon hash de base, montrer le diff, garder une sauvegarde et refuser les conflits. Consultez l’[intégration hôte](doc:integration#host).

Les workspaces de tâches MCP sont temporaires. Exportez vers un dossier durable **avant** `cy_finish_task`. Rouvrez cet export après nettoyage ; la fin d’un appel MCP ne signifie pas à elle seule la fin du job GPU.
