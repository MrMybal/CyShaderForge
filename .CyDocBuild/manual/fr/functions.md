---
id: functions
title: Découvrir et réutiliser les fonctions HLSL
description: Trouver les fonctions répétées, créer des jeux d’entrée contrôlés et valider un remplacement réutilisable.
section: Expériences
parent: desktop
order: 13
sourceRevision: 1
previous: pipelines
next: memory
---

## Découvrir sans exécuter {#discovery}

La découverte s’exécute sur CPU au chargement des projets enregistrés, à la préparation du contexte ou au traitement des variantes ; les scans explicites acceptent aussi fichiers HLSL, dossiers, manifestes de projet et captures Unreal vérifiées. Elle trouve définitions lexicales exactes, définitions renommées, fonctions similaires et appels statiques. La similarité aide à chercher ; elle ne prouve pas l’équivalence du comportement.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py functions-scan app/demo/functions/repeated.hlsl
& $py app/cysf.py functions-query --query Evaluate00
```

Les résultats comprennent occurrences, lignes, appelants et empreintes distinctes des dépendances/contexte compilateur. Les scans ne téléchargent pas d’includes et ne copient pas de moteur. Limites : 512 fichiers, 32 MiB au total et 2 MiB par source ; découpez explicitement les grands inventaires. `--function-index-dir` ou `CYSF_FUNCTION_INDEX_DIR` choisit l’index durable. La limite par défaut de la base est 32 MiB ; configurez explicitement `CYSF_FUNCTION_INDEX_MAX_MIB` si nécessaire.

## D’une fonction à un remplacement réutilisable {#reuse}

1. Utilisez `functions-plan` pour choisir une cible dans une capture vérifiée.
2. Créez un jeu d’essai avec `functions-fixture`, en déclarant domaines des paramètres et entrées déterministes. Les deux versions reçoivent les mêmes octets sauvegardés. Textures, ressources opaques et dérivées demandent un jeu compute ou pixel explicite.
3. Exécutez l’expérience référence/candidat habituelle. Préservez signature, dépendances et autorisations numériques.
4. Utilisez `functions-record` avec un `contract.input_domain` explicite. Le candidat doit être un enfant direct valide de l’original dont la seule modification lexicale est le corps de la fonction sélectionnée. Les sorties enregistrées sont revérifiées indépendamment.
5. Interrogez `functions-library` ; `functions-apply` écrit un nouveau candidat pour les correspondances exactes. Les correspondances renommées ou proches demandent une revue. Compilez et validez dans le contexte cible.

Les domaines utilisent `min`/`max`, une liste cyclique `values` ou des `bits` uint32 pour les flottants encodés. Définissez diviseurs valides et encodages des normales/textures. Les jeux d’essai acceptent 4096 lignes et 2 MiB de source/entrées ; la bibliothèque conservée est plafonnée à 32 MiB.

## Inspecter avant de mesurer {#spirv}

`spirv-inspect` compare du SPIR-V brut ou des conteneurs Unreal non compressés pris en charge, en vérifiant frontières des instructions et encadrement du payload. Il fournit taille, nombres d’instructions, branches et lectures de textures. Ce n’est ni un validateur sémantique ni une estimation de temps. Le compilateur peut intégrer ou supprimer des fonctions ; mesurez toujours le workload complet résultant. La réutilisation ne transfère aucun ancien score de gain et n’installe aucun override Unreal.
