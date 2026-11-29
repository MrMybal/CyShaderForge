---
id: unreal-scenes
title: Valider un shader dans une scène Unreal
description: Utiliser références répétées et sonde visible pour établir la contribution réelle du shader sélectionné.
section: Unreal Engine
parent: unreal
order: 31
sourceRevision: 1
previous: unreal
next: unreal-ui
---

## Préparer des entrées représentatives {#prepare}

Enregistrez carte et assets. Capturez un bundle de scène avec un plan explicite : carte, matériau ou shader choisi, caméras, résolution et réglages de rendu. Le bundle conserve dépendances récursives, configuration, identités des modules natifs et shader résident. Tout changement demande une nouvelle capture. Pour un projet existant, travaillez dans une copie privée distincte.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-scene-capture SCENE_PLAN_JSON --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0 --destination NEW_SCENE
& $py app/cysf.py unreal-scene-validate EXPERIMENT --variant CANDIDATE_ID --probe-variant PROBE_ID --scene NEW_SCENE --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0
```

Remplacez les majuscules par les vrais chemins/identifiants de la capture native et de l’expérience compilée. **Résultat attendu :** images par vue, requêtes d’essai, identités natives et bilan revérifié indépendamment.

## Pourquoi une sonde est nécessaire {#validation}

Le replay compare les originaux répétés, le candidat, une sonde de contribution visible distincte et l’original restauré. Un candidat identique n’est significatif que si la référence est stable et que la sonde démontre l’effet du shader sélectionné sur les vues déclarées.

```diagram
{"type":"flow","title":"Décider pour une scène","description":"Vérifier la stabilité de la référence et la contribution du shader avant de juger les images du candidat.","nodes":[{"id":"original","label":"Répéter l’original","x":0,"y":0},{"id":"candidate","label":"Afficher le candidat","x":230,"y":0},{"id":"probe","label":"Afficher une sonde distincte","x":460,"y":0},{"id":"restore","label":"Restaurer l’original","x":690,"y":0}],"edges":[{"from":"original","to":"candidate"},{"from":"candidate","to":"probe"},{"from":"probe","to":"restore"}]}
```

Une référence instable ou une sonde invisible donne `inconclusive`. Un candidat exercé sur référence stable mais produisant des sorties fausses donne `rejected_outputs`. `passed` couvre seulement les cas déclarés et le contexte exact ; il ne prouve pas de gain en jeu et n’autorise pas le cook.

## Étendre prudemment le workload {#providers}

Les essais UE 5.5.4/D3D12 nommés couvrent Global vertex/pixel, Mesh Material vertex/pixel, matériaux éclairés et post-process sur les GPU qualifiés. Les autres vertex factories, Niagara, OCIO, Compute Framework et shader maps spécialisées demandent des fournisseurs de replay avec ressources et passes représentatives. Le hook compilateur commun capture largement le contexte, mais chaque voie d’exécution demande son scénario.

Pour des lignes explicites répétées, utilisez les [suites de scènes reprenables](doc:campaigns#desktop). Pour les matériaux UI, utilisez la [validation Slate](doc:unreal-ui) plutôt qu’un plan de caméras du monde.
