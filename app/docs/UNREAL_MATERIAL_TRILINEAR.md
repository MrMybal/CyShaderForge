# Unreal 0.17 : filtrage trilinéaire et LOD fractionnaires


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/textures) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/textures)

Le profil `controlled_material_trilinear_v1` ajoute le matériau unlit `/Game/CysfDemo/M_Trilinear` et le shader `FCysfMaterialTrilinearPS`. Il exécute le binaire candidat avec une instance dynamique Unreal. Les profils [point](UNREAL_MATERIAL_TEXTURES.md) et [bilinéaire à LOD entier](UNREAL_MATERIAL_MIPS.md) conservent leurs identités et formats.

## Contrat de sampling

| Clé | Asset | Mips | Sampler |
|---|---|---|---|
| `a` | `/Game/CysfDemo/T_CysfTriA` | 8×8, 4×4, 2×2, 1×1 | trilinéaire, wrap U/V |
| `b` | `/Game/CysfDemo/T_CysfTriB` | 4×4, 2×2, 1×1 | trilinéaire, clamp U/V |

Les textures sont linéaires RGBA16F, sans streaming ni génération automatique de mips. Les motifs sont distincts entre niveaux et le plugin conserve les mips existants. Le graphe Material utilise `TextureSampleParameter2D`, `TMVM_MipLevel`, `TF_Trilinear` et les paramètres dynamiques `CysfTexture`, `CysfMip` et `CysfGain`. Le biais de mip lié à la vue est désactivé.

Les LOD sont explicites, par pas de **1/16**, compris entre zéro et le dernier niveau de la texture choisie. L'opération HLSL [SampleLevel](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx-graphics-hlsl-to-samplelevel) utilise la partie fractionnaire du LOD pour le mélange entre les niveaux lorsque le sampler filtre les mips linéairement.

Le profil applique une grille UV explicite afin de conserver un oracle reproductible. Pour `low = floor(lod)` et `high = min(low+1, dernier_mip)`, les UV sont placés sur une grille de **1/4 de texel du mip `high`**, y compris lorsque la partie fractionnaire vaut zéro :

```text
uv = (position.xy * inverse_extent) * uv_scale + uv_offset
grid = dimensions_du_mip_high * 4
uv = floor(uv * grid + 0.5) / grid
```

Le shader reçoit `CysfInvExtent`, `CysfUVTransform` et `CysfSampleGrid`. L'oracle CPU lit les quatre voisins de chaque mip, applique wrap/clamp et le bilinéaire, puis mélange les deux résultats avec la fraction du LOD. Il applique ensuite le gain, le clamp positif de l'émissif et la conversion half Direct3D vers zéro. La conversion de sortie intervient **après le mélange des mips**. Le vérificateur Python recalcule les résultats depuis les texels exportés, avec la tolérance absolue 0.0001, et refuse les canaux non finis.

Les huit cas prédéfinis couvrent LOD 0, 0.25, 0.5, 0.9375, 1.5, dernier mip, changement de texture/clamp et gain nul. Chacun utilise 1×1, 2×3, 7×5, 16×16 et 31×17, soit **40 images par validation**. Le rapport identifie exactement les cas vérifiés. Le profil ne qualifie pas les UV arbitraires sans cette grille ni les dérivées implicites d'une scène.

## Format, MCP/SDK et exports

`unreal_capture` accepte `kind: material_trilinear_fixture`. Le paramètre optionnel `material_texture_inputs` suit le [schéma d'entrées trilinéaires](../cyshaderforge/schemas/unreal-material-trilinear-inputs-v1.schema.json), avec `oracle: trilinear_emissive_coarse_grid4_v1`. L'exemple [material-trilinear-inputs.v1.json](../../examples/unreal/material-trilinear-inputs.v1.json) comporte quatre cas, dont un LOD 1.0625. Un lot refuse un contexte ou une suite d'entrées modifiés après sa création.

Le [schéma de contexte](../cyshaderforge/schemas/unreal-material-trilinear-context-v1.schema.json) reprend le stockage des mips RGBA16F little-endian : un fichier par texture, niveaux contigus, `mip_layout` avec dimensions et offsets en octets, SHA256 de l'asset et du fichier de texels. Le filtre déclaré vaut `trilinear`. Le plugin compare le sampler, les dimensions, les mips et tous les octets sources aux ressources actives.

Les captures, lots reprenables et exports conservent ce contexte. Les prompts et datasets de la mémoire des transformations embarquent les texels complets en base64, leur plan de mips et les LOD de chaque cas. La validation seule ne donne pas de score de gain positif et n'entraîne pas de modèle.

```powershell
runtime/python/Scripts/python.exe app/cysf.py unreal-capture material_trilinear_fixture `
  --engine C:/UnrealEngine/UE_5.5 `
  --host-project integrations/unreal/Host/ShaderForgeHost.uproject `
  --backend d3d12 --adapter 0 --destination data/my-trilinear-capture `
  --material-texture-inputs-file examples/unreal/material-trilinear-inputs.v1.json

runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py `
  --kind material_trilinear --adapter 0 --destination data/my-trilinear-qualification
```

Dans l'onglet Unreal de CyUI, utiliser **Préparer le matériau trilinéaire à LOD fractionnaires**. Le champ JSON texture accepte la suite personnalisée ; vide, il emploie les huit cas prédéfinis. La vue d'expérience indique les LOD fractionnaires, les mips, le filtre et les empreintes des ressources.

## Qualification et limites

Le [rapport 0.17](../../data/reports/unreal017/VALIDATION.md) précise les tests effectivement terminés, les GPU/pilotes et les lectures conservées. Le contrôle incorrect MCP remplace le LOD de `SampleLevel` par `floor(lod)` : le cas LOD zéro peut rester correct, alors que les cas fractionnaires doivent déclencher un rejet global.

Ce profil cible D3D12 sous Unreal 5.5.4. Les autres formats de textures, sRGB, compression, cube/array, textures virtuelles, anisotropie, dérivées implicites et ressources de scène nécessitent encore leurs contrats. Les passes Material/Mesh arbitraires, les scènes représentatives, le cook réel et le replay Vulkan Unreal restent à qualifier. Aucun gain ni temps GPU n'est revendiqué par ce jalon.
