---
id: pipelines
title: Choisir un backend et un pipeline
description: Adapter le workload aux capacités réelles du GPU et au contrat de ressources pris en charge.
section: Référence
parent: project-format
order: 61
sourceRevision: 1
previous: project-format
next: functions
---

## La prise en charge comprend plusieurs capacités {#support}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices --backend vulkan
& $py app/cysf.py capabilities --backend vulkan --adapter 0
```

| Workload | Contrat d’exécution |
| --- | --- |
| Compute | Buffers/textures/constantes et dispatch déclarés |
| Vertex/pixel, geometry, hull/domain | Pipeline raster lié hors écran et états déclarés |
| Mesh/amplification | Mesh + pixel, amplification facultatif, groupes directs sur GPU compatible |
| RayQuery inline | Jeux d’entrée compute, structures d’accélération natives et capacités requises |
| Ray tracing dédié | Pipeline DXR/Vulkan, tables de shaders, triangles ou AABB procédurales |
| Shader Unreal | Capture/compilation native puis workload ou scène représentative distincte |

Les fonctions et formats du périphérique déterminent l’exécution possible. Aucun GPU logiciel n’est substitué silencieusement. La lecture MSAA profondeur/stencil, `SV_StencilRef`, les séquences mixtes compute/raster, l’indexation bindless/non uniforme et les scènes ray tracing dynamiques restent hors du contrat général documenté.

## Configurer D3D12 et Vulkan {#vulkan}

D3D12 utilise DXC depuis PATH ou le SDK Windows ; `CYSF_DXC` et `CYSF_WORKER` sélectionnent des chemins explicites. Vulkan utilise le loader système et le compilateur SPIR-V ; `CYSF_DXC_SPIRV` et `CYSF_VULKAN_WORKER` les remplacent. Comparez les variantes dans le même backend et le même contexte.

Les espaces de registres sont explicites. En v1 Vulkan, le set 0 associe `tN` à N, `uN` à 32+N et `b0` à 64. En v2, utilisez les espaces déclarés du projet et le contrat du schéma. La réflexion vérifie les layouts avant exécution. Temps de transfert hôte et portée de passe Vulkan restent identifiés séparément dans les résultats.

## Tableaux et compute multipasse {#advanced}

Les tableaux fixes de descripteurs demandent les entrées de chaque élément et une ABI cohérente. `descriptor_array` utilise une `size` déclarée et un `index` par ressource (2 à 32 éléments). Il n’active pas de ressources bindless non bornées.

`pipeline.type: compute_sequence` décrit 2 à 16 passes ordonnées partageant les allocations GPU. `selected_pass` désigne la seule source modifiable. Les sources des autres passes restent immuables. Les UAV sont réinitialisés avant la chaîne entière, pas entre les passes. Des barrières conservatrices rendent les écritures visibles. Comparez le temps total apparié ; les métriques par passe expliquent le comportement sans remplacer ce total.

## Ray tracing {#ray-tracing}

RayQuery inline et pipelines dédiés ont des contrats distincts. Les étapes dédiées comprennent raygeneration, miss, closesthit, anyhit, callable et intersection. Les scènes étendues acceptent triangles indexés uint16/uint32, bibliothèques nommées, enregistrements multiples et constantes locales uint32. Vérifiez bornes des indices, entrées uniques et références des tables avant exécution. Ces scènes statiques ont des ressources explicites ; un shader de jeu cuit demande toujours son contexte hôte.

Quest 3/Adreno 740 a exercé compute, des cas raster hors écran nommés et RayQuery inline. Son pilote qualifié n’expose ni mesh/amplification ni pipelines ray dédiés. Consultez la [préparation Android](doc:quest).
