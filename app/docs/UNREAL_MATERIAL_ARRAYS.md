# Unreal 0.18 : textures en tableaux et sélection de couche


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/arrays) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/arrays)

Le profil `controlled_material_array_v1` ajoute le matériau unlit `/Game/CysfDemo/M_ArrayTextured` et le shader Material `FCysfMaterialArrayPS`. Il exécute le binaire compilé de chaque variante avec une instance dynamique Unreal et une vraie ressource `UTexture2DArray`. Les profils [Texture2D point](UNREAL_MATERIAL_TEXTURES.md), [bilinéaire](UNREAL_MATERIAL_MIPS.md) et [trilinéaire](UNREAL_MATERIAL_TRILINEAR.md) conservent leurs identités.

## Ressources et cas

| Clé | Asset | Dimensions par couche | Couches | Adressage U/V |
|---|---|---|---|---|
| `a` | `/Game/CysfDemo/T_CysfArrayA` | 4×4 | 3 | wrap |
| `b` | `/Game/CysfDemo/T_CysfArrayB` | 3×2 | 2 | clamp |

Les tableaux sont linéaires RGBA16F, sans streaming, avec un seul mip et un sampler point. Les couleurs diffèrent entre couches pour détecter une mauvaise sélection. Les ressources sont créées depuis des données sources contenant toutes les couches, sans dépendre d'une liste d'assets Texture2D externes.

Le graphe utilise `TextureSampleParameter2DArray`. Il concatène les coordonnées UV et le paramètre scalaire `CysfLayer`, échantillonne explicitement le mip zéro puis multiplie le RGB par `CysfGain`. Le résultat passe par le clamp positif de l'émissif ; l'alpha de sortie vaut 1. L'instance dynamique peut changer le tableau, la couche et le gain entre les cas. L'adaptateur exige une couche entière dans les limites de la ressource choisie ; les valeurs fractionnaires et hors limites sont refusées.

Les huit cas prédéfinis couvrent les trois couches de `a`, les changements de tableau, wrap/clamp, gain nul et gain négatif. Chaque cas utilise 1×1, 2×3, 7×5, 16×16 et 31×17, soit **40 images par validation**. Les coordonnées sont `((x+0.5)/W, (y+0.5)/H) * uv_scale + uv_offset`. Ce profil point n'ajoute pas la grille UV des profils bilinéaire et trilinéaire.

Le plugin vérifie l'asset actif, son format, ses dimensions, son nombre de couches, son mip et son sampler. Il compare aussi tous les texels sources aux octets capturés et contrôle que le render proxy référence le tableau demandé. L'oracle indépendant sélectionne la couche, fait le lookup point avec wrap/clamp, applique gain et clamp de l'émissif, puis la conversion RGBA16F Direct3D vers zéro. Python recalcule les verdicts depuis les lectures conservées, avec la tolérance absolue 0.0001 et refus des valeurs non finies.

## Format d'intégration

L'opération `unreal_capture` accepte `kind: material_array_fixture`. Le paramètre optionnel `material_texture_inputs` suit le [schéma d'entrées array](../cyshaderforge/schemas/unreal-material-array-inputs-v1.schema.json), avec `oracle: point_array_emissive_v1`. Chaque cas possède `id`, `texture`, `layer`, `uv_scale`, `uv_offset` et `gain`. Le format accepte 1 à 16 cas, des identifiants uniques, des UV/gains finis entre −4 et 4 par pas de 1/16, et une couche entière entre 0 et le dernier indice disponible.

Le [contexte array](../cyshaderforge/schemas/unreal-material-array-context-v1.schema.json) décrit les dépendances avec `kind: texture2darray`, `width`, `height`, `layers`, `mips: 1`, `format: rgba16f_le`, `filter: nearest`, `address` et `srgb: false`. Il conserve les snapshots d'assets et leurs SHA256.

`texels_file` contient toutes les couches du mip zéro, dans l'ordre croissant, chaque couche rangée par lignes puis pixels RGBA half little-endian. `layer_layout` indique pour chaque couche `layer` et `offset` **en octets** depuis le début du fichier. Les offsets doivent être contigus, sans recouvrement ni permutation. Le fichier entier possède un SHA256. Sa longueur vaut `width * height * layers * 8`.

Les captures, lots reprenables et exports conservent les fichiers et leur plan de couches. Les prompts et datasets de la mémoire des transformations embarquent les texels complets en base64 avec leurs identités, dimensions et couches sélectionnées. Ils restent exploitables après nettoyage du travail temporaire. La validation seule conserve un label neutre pour les gains ; aucun entraînement de modèle n'est lancé.

## Utilisation

Un [exemple à quatre cas](../../examples/unreal/material-array-inputs.v1.json) est fourni :

```powershell
runtime/python/Scripts/python.exe app/cysf.py unreal-capture material_array_fixture `
  --engine C:/UnrealEngine/UE_5.5 `
  --host-project integrations/unreal/Host/ShaderForgeHost.uproject `
  --backend d3d12 --adapter 0 --destination data/my-array-capture `
  --material-texture-inputs-file examples/unreal/material-array-inputs.v1.json

runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py `
  --kind material_array --adapter 0 --destination data/my-array-qualification
```

Dans CyUI, onglet Unreal, **Préparer le matériau Texture2DArray à plusieurs couches** prépare le profil. Le champ JSON texture permet de fournir les cas personnalisés ; vide, il utilise les huit cas prédéfinis. La vue d'expérience indique la couche de chaque cas, le nombre de couches, le format, le filtre et les empreintes des ressources. Les opérations MCP/SDK partagent le même contrat que la CLI.

## Portée

Le [rapport 0.18](../../data/reports/unreal018/VALIDATION.md) identifie les tests terminés, les GPU/pilotes et les lectures conservées. Le contrôle incorrect MCP force l'échantillonnage de la couche zéro : le cas utilisant cette couche reste correct, tandis que les cas utilisant d'autres couches doivent provoquer un rejet global.

Le profil cible D3D12 sous UE 5.5.4 et une passe Material unlit contrôlée. Les tableaux avec plusieurs mips, filtrage bilinéaire/trilinéaire, sRGB ou compression, ainsi que les textures cube/volume/virtuelles demandent encore leurs contrats et cas. Les passes Material/Mesh arbitraires, ressources de scène, scènes représentatives, cook réel, versions Unreal suivantes et replay Vulkan Unreal restent à qualifier. Aucun temps GPU ni gain de performance n'est revendiqué par ce jalon.
