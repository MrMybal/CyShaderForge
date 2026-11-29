---
id: unreal-materials
title: Choisir un profil de validation Material
description: Distinguer paramètres et textures contrôlés du replay de scènes natives.
section: Unreal Engine
parent: unreal
order: 33
sourceRevision: 1
previous: unreal-ui
next: unreal-cook
---

## Profils contrôlés {#profiles}

Les adaptateurs raster/Material contrôlés exécutent les artefacts compilés sélectionnés avec ressources déclarées et valeurs attendues indépendantes. Ils servent à une expérience numérique bornée. Ils ne reproduisent pas des Mesh Materials, éclairages ou états de scène arbitraires. Utilisez le [parcours en scènes](doc:unreal-scenes) pour une contribution représentative à l’image.

## Entrées scalaires et vectorielles {#parameters}

`material_parameters_fixture` capture le Material émissif linéaire contrôlé avec plusieurs cas d’entrée scalaires/vectoriels nommés. Fournissez `--material-inputs-file` pour personnaliser son contrat public. Gardez source/contexte exacts, dépendances et règles numériques avec chaque essai ; modifier le plan d’entrée change la portée.

## Texture2D et sélection des mips {#textures}

| Profil | Comportement déclaré |
| --- | --- |
| Point | Texture2D half linéaire, filtre point, mip 0, wrap/clamp |
| Bilinéaire | Grille UV et mip entier explicite |
| Trilinéaire | Grille UV et LOD fractionnaire explicite |

Choisissez `material_texture_fixture`, `material_mips_fixture` ou `material_trilinear_fixture` dans `unreal-capture`, avec `--material-texture-inputs-file` si nécessaire. Les profils gardent des identités distinctes. Octets natifs, sampler, format et dimensions sont vérifiés ; la vérification indépendante des lectures applique l’oracle du profil capturé. Un LOD explicite ne qualifie ni dérivées implicites ni textures de scène arbitraires.

## Tableaux de textures {#arrays}

`material_array_fixture` utilise `controlled_material_array_v1` : `UTexture2DArray` RGBA16F linéaire, filtre point, mip 0 et couche entière explicite. Les cas font varier tableau, couche, UV et gain. `layer` doit rester dans les bornes. La suite fournie a huit entrées sur cinq tailles. Les autres filtres/mips et couches fractionnaires demandent un autre contrat.

## Évaluation différentielle du Material généré {#differential}

`app/scripts/prepare_unreal_material_replay.py` convertit une capture pixel native vérifiée en projet portable v2. Il garde `CalcPixelMaterialInputs` et ses helpers et fournit aux versions originale/candidate les mêmes entrées stockées. Inspectez le layout SPIR-V avant exécution, puis utilisez les opérations run/propose/inspect/export habituelles sur la cible GPU souhaitée.

Cet adaptateur cible le layout UE 5.5 non-Substrate. Il compare les attributs Material générés, pas toute la base pass native, l’éclairage, le skinning, les textures de scène, le MSAA ou le multiview. Même réussis, ces tests demandent compilation native, vérification ABI et validation hôte avant un override durable.
