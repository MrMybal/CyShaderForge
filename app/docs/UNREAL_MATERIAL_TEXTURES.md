# Unreal 0.15 : Material texturé et dépendances reproductibles


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/textures) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/textures)

Le [profil Texture2DArray 0.18](UNREAL_MATERIAL_ARRAYS.md) complète les profils Texture2D avec plusieurs couches sélectionnables et conservées dans les exports.

Le [profil bilinéaire à mips explicites de la version 0.16](UNREAL_MATERIAL_MIPS.md) complète ce profil point. Les identités, formats et expériences du profil point restent conservés.

Le workload `controlled_material_texture_v1` exécute le **binaire candidat** du shader `FCysfMaterialTexturePS`, de famille Material, avec le matériau unlit `/Game/CysfDemo/M_Textured`. Il utilise de vrais assets `UTexture2D`, une `UMaterialInstanceDynamic` et le buffer Material évalué par Unreal. Les autres workloads [raster](UNREAL_RASTER.md) et [paramètres](UNREAL_MATERIAL_INPUTS.md) restent disponibles.

Le graphe échantillonne le paramètre `CysfTexture`, multiplie son RGB par le scalaire `CysfGain`, puis passe par l’émissif standard `max(0, couleur)`. L’alpha de sortie vaut 1. La passe contrôlée utilise un triangle plein écran et une cible RGBA16F ; elle ne représente pas le renderer complet d’une scène.

## Textures, coordonnées et comparaison

La fixture prépare deux assets dans le projet hôte :

| Clé | Asset | Dimensions | Données et échantillonnage |
|---|---|---|---|
| `a` | `/Game/CysfDemo/T_CysfA` | 4 × 4 | motif RGB half, point, répétition U/V |
| `b` | `/Game/CysfDemo/T_CysfB` | 3 × 2 | motif RGB half incluant du HDR, point, clamp U/V |

Ces textures sont linéaires, sans sRGB, sans streaming et avec un seul mip. La source est RGBA16F et la ressource GPU doit être `PF_FloatRGBA`. La compilation du matériau désactive le biais de mip lié à la vue et fixe explicitement le niveau 0. Le plugin attend les tâches de cache des textures avant d’utiliser leurs données, via l’[API Unreal 5.5 FinishCachePlatformData](https://dev.epicgames.com/documentation/unreal-engine/API/Runtime/Engine/Engine/UTexture/FinishCachePlatformData?application_version=5.5).

Pour le pixel `(x,y)` d’une cible `(W,H)`, le shader fournit au matériau les coordonnées `((x+0.5)/W, (y+0.5)/H) * uv_scale + uv_offset`. Elles sont préparées avec les constantes `CysfInvExtent` et `CysfUVTransform`, dont les bindings sont conservés dans le reçu de compilation. Le registre d’un uniform buffer vient de son champ `buffer` dans la table Unreal ; il ne faut pas le confondre avec son offset `base`. Le contrôle ABI conserve les allocations de l’original.

Le plugin vérifie les textures actives par empreinte d’asset, compare les texels capturés à leur source Unreal et vérifie dimensions, format, mip, couleur et adressage. À chaque cas, il change le paramètre de texture de l’instance et contrôle que le render proxy référence effectivement l’asset déclaré. Seuls les types de ressources Material texture/sampler prévus sont autorisés par cet adaptateur.

Les cas prédéfinis sont `base`, `wrap`, `clamp` et `zero`. Chacun est testé sur **1×1, 2×3, 7×5, 16×16 et 31×17**, soit **20 images par validation**. L’oracle CPU effectue le lookup point depuis les texels capturés, applique gain et clamp de l’émissif, puis la conversion half Direct3D vers zéro. Les lectures RGBA32F little-endian sont conservées et vérifiées indépendamment par Python, avec une tolérance absolue 0.0001 et refus des canaux non finis.

La variante incorrecte du démonstrateur décale d’un pixel la coordonnée transmise à l’original. Certains cas peuvent rester identiques, notamment le gain nul ; les différences détectées ailleurs rejettent la variante entière. Ce contrôle ne constitue pas une proposition d’optimisation.

## Format des dépendances et entrées

`material_context` conserve le snapshot du matériau et son identité de shader, plus `dependencies`. Chaque dépendance possède : `key`, `kind: texture2d`, `asset_path`, `asset_file`, `asset_sha256`, `texels_file`, `texels_sha256`, `width`, `height`, `format: rgba16f_le`, `filter: nearest`, `address: wrap|clamp`, `mips: 1`, `srgb: false`. Voir le [schéma de contexte](../cyshaderforge/schemas/unreal-material-texture-context-v1.schema.json).

Les fichiers sont confinés au bundle et déclarés dans les empreintes de la capture. Le snapshot général conserve le matériau, les deux assets et leurs texels, avec des chemins relatifs. Les lots comparent leur contexte au snapshot de l’index initial après normalisation des chemins ; changer une empreinte, un réglage ou une entrée ne passe pas pour une reprise identique.

La suite `input_suite` suit le [schéma d’entrées texture v1](../cyshaderforge/schemas/unreal-material-texture-inputs-v1.schema.json) : `schemaVersion: 1`, `oracle: point_texture_emissive_v1`, puis 1 à 16 cas avec `id`, `texture: a|b`, `uv_scale[2]`, `uv_offset[2]`, `gain`. Les valeurs sont finies, entre -4 et 4, par pas de 1/16. Les identifiants sont uniques et confinés à des lettres minuscules, chiffres, `_` et `-`, sur au plus 32 caractères. Les ressources sont bornées à 16×16 texels, finis, de valeur absolue au plus 16.

L’asset actif dans le projet hôte doit toujours correspondre au snapshot. L’export conserve les assets pour leur reproduction, sans les installer automatiquement ni modifier d’autres projets Unreal.

## Agents et mémoire

`unreal_prepare` fournit `material_resource_inputs` avec les métadonnées et les texels encodés dans `texels_base64`. Le format est RGBA16F little-endian, avec SHA-256 : l’agent peut inspecter les entrées sans dépendre d’un fichier temporaire disparu. La mémoire conserve les mêmes données dans `resource_inputs` des observations JSONL. Ces données ne remplacent pas les assets et le projet hôte nécessaires pour réexécuter le shader dans Unreal.

Les transformations, sources, paramètres, écarts et preuves sont conservés. Une compilation seule ou une validation d’image seule reste neutre dans le score des gains mesurés. Aucun entraînement ni envoi de données n’est déclenché par cet export.

## CLI et MCP/SDK CyToolsCore

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$ue='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
$cli='./runtime/python/Scripts/cysf.exe'

# Omettre --material-texture-inputs-file pour les quatre jeux prédéfinis.
& $cli unreal-capture material_texture_fixture --engine $ue --host-project $hostProject `
    --adapter 1 --destination data/texture-fixture-new `
    --material-texture-inputs-file examples/unreal/material-texture-inputs.v1.json
& $cli unreal-capture debug_dump --engine $ue --host-project $hostProject `
    --source data/texture-fixture-new/material-capture.json --shader-type FCysfMaterialTexturePS `
    --destination data/texture-capture-new
& $cli unreal-import data/texture-capture-new --destination data/texture-experiment-new
& $cli unreal-prepare data/texture-experiment-new
```

L’agent soumet ensuite le HLSL complet avec `unreal-propose`. `unreal-validate --workload auto` vérifie la référence et le candidat sur le RHI ; `unreal-export` conserve le tout. L’opération MCP/SDK `unreal_capture` utilise `kind: material_texture_fixture` et l’objet facultatif `material_texture_inputs`. Les opérations de lots existantes préservent automatiquement les dépendances après export, nettoyage MCP et reprise.

Dans CyUI, l’onglet **Unreal** propose « Préparer le matériau texturé (point, répétition / clamp) » et un champ de fichier JSON facultatif. Extraire le type `FCysfMaterialTexturePS`, importer sa capture, puis proposer une variante. La section des entrées affiche les paramètres, dimensions, formats, adressages et empreintes. Le filtre par cas ne modifie pas le verdict global.

Pour un moteur précompilé et des projets distincts compilant en même temps, le script propose `-ConcurrentInstalledProject`. Il utilise l’option officielle UBT `-NoMutex`, les sorties privées du projet hôte, un journal unique sous `Host/Saved/BuildLogs`, quatre actions au maximum et désactive UBA/XGE pour ce build. Il refuse cette option pour un moteur source. Le comportement par défaut conserve `-WaitMutex` ; éviter plusieurs builds simultanés du même projet hôte.

## Reproduction et limites

```powershell
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py --kind material_texture --adapter 0 --destination data/texture-qualification-new
$env:CYSF_UNREAL_TEST='1'
runtime/python/Scripts/python.exe -m pytest app/tests/test_unreal015_mcp.py -q
```

La [qualification 0.15](../../data/reports/unreal015/VALIDATION.md) distingue matériels, builds, cas et parcours réellement vérifiés. Ce premier adaptateur prend en charge les deux textures contrôlées et le filtrage point au mip 0. Filtrage linéaire/trilinéaire, autres mips, sRGB, textures virtuelles, tableaux/cubes/volumes, matériaux arbitraires et scènes Material/Mesh exigent d’autres contrats et essais. Le cook réel, Unreal/Vulkan, UE 5.6–5.8 et Quest restent à qualifier séparément. Aucun gain de shader ou de jeu n’est revendiqué par ces validations.
