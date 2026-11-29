---
id: project-format
title: Décrire un projet de shader portable
description: Déclarer les ressources complètes, les cas d’entrée, les contraintes numériques et l’état du pipeline.
section: Référence
order: 60
sourceRevision: 1
previous: experiments
next: pipelines
---

Un bundle est un dossier contenant `project.cysf.json` en UTF-8 et ses fichiers source/données. Les chemins sont relatifs à ce fichier. Partez d’une démonstration complète générée et modifiez une copie ; un shader seul ne fournit pas les données et états de pipeline nécessaires à son exécution.

## Champs communs aux projets {#fields}

| Champ | Contenu à fournir |
| --- | --- |
| `schemaVersion`, `name`, `backend` | Version acceptée, nom lisible, `d3d12` ou `vulkan` |
| `source` | Fichier principal, includes exhaustifs, entrée, profil, options autorisées et définitions |
| `resources` | Noms, types, bindings SRV/UAV/CBV, espaces et dispositions |
| `tests` | Entrées nommées, valeurs initiales, constantes, domaines de dispatch/draw et sorties indépendantes facultatives |
| `comparison` | Tolérances absolue/relative et politique des non-finis |
| `constraints` | Autorisations numériques, changements de groupes permis et restrictions de transformation |
| `benchmark` | Cas sélectionnés, échauffements, répétitions, appariement et politique de stabilité/acceptation |
| `integration` | Métadonnées opaques du producteur/hôte ; ce bloc n’exécute aucune commande |

## Projets compute existants : v1 {#v1}

La version 1 reste acceptée. Elle décrit jusqu’à 16 buffers structurés scalaires de quatre octets, `uint32`, `int32` ou `float32`, dans l’espace de registres 0. Au moins un UAV observable est nécessaire. Les constantes occupent jusqu’à 32 DWORDs en `b0, space0` ; fournissez le padding HLSL, par exemple `[Count, 0, 0, 0]`. Encodez les constantes flottantes par leurs bits IEEE754 uint32.

Chaque ressource demande exactement une source d’entrée : fichier, `values` inline ou `generator` fill/random. Les fichiers ont exactement la longueur déclarée. Les fichiers `expected` indépendants, s’ils existent, doivent couvrir tous les UAV. `groups` déclare des groupes fixes ; `elements` dérive les groupes du `numthreads` réfléchi. Ne spécifiez pas les deux. Sans ces champs, le domaine est `[count,1,1]`.

## Ressources étendues et graphisme : v2 {#v2}

Utilisez la v2 pour les buffers structurés/vectoriels/bruts/typés, textures et samplers, constant buffers explicites et pipelines graphiques. Les champs structurés demandent offsets et stride explicites ; le padding n’est pas comparé comme une valeur du shader. Lire une chaîne de mips et écrire un mip sélectionné correspondent à des vues différentes. Déclarez des formats et jeux d’entrée complets adaptés aux vues.

Les projets raster décrivent étapes liées, buffers de sommets/indices, topologie, instances et nombres de dessins. Les états comprennent une à huit cibles couleur, clear/blend/masques, profondeur/stencil et MSAA pris en charge. Seule la source sélectionnée change ; étapes liées et ressources restent dans le contexte immuable. Consultez les [pipelines](doc:pipelines) pour les tableaux de descripteurs, séquences et ray tracing.

## Vérifier avant l’exécution {#checks}

Les includes littéraux relatifs doivent être déclarés, noms et bindings doivent être uniques, et la réflexion doit correspondre aux layouts et groupes déclarés. Le périphérique peut imposer des limites plus strictes que le schéma. Conservez des cas limites comme les groupes partiels et tailles frontières. Fixez les tolérances d’après le contrat numérique, pas simplement pour faire passer un candidat fautif.
