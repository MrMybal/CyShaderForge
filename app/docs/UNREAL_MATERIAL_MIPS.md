# Unreal 0.16 : filtrage bilinéaire et mips explicites


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/textures) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/textures)

Le [profil trilinéaire 0.17](UNREAL_MATERIAL_TRILINEAR.md) complète ce profil avec des LOD fractionnaires. Le profil bilinéaire conserve son format et ses preuves antérieures.

Le profil `controlled_material_mips_v1` ajoute un matériau unlit `/Game/CysfDemo/M_MipTextured` et le shader Material `FCysfMaterialMipPS`. Il exécute le binaire compilé de chaque variante avec une instance dynamique Unreal. Le profil [point/mip 0 de la version 0.15](UNREAL_MATERIAL_TEXTURES.md) reste distinct et conserve son format.

## Ressources et cas vérifiés

| Clé | Asset | Chaîne de mips | Adressage |
|---|---|---|---|
| `a` | `/Game/CysfDemo/T_CysfMipA` | 8×8, 4×4, 2×2, 1×1 | wrap U/V |
| `b` | `/Game/CysfDemo/T_CysfMipB` | 4×4, 2×2, 1×1 | clamp U/V |

Les textures sont linéaires RGBA16F, sans streaming ni génération automatique de mips. Les niveaux contiennent des motifs distincts créés explicitement, et sont conservés avec `TMGS_LeaveExistingMips`. Le sampler est bilinéaire (`TF_Bilinear`) ; le graphe Material utilise un `TextureSampleParameter2D` en mode `TMVM_MipLevel`, avec les paramètres dynamiques `CysfTexture`, `CysfMip` et `CysfGain`. Le biais de mip lié à la vue est désactivé.

Chaque cas déclare un **LOD entier**, borné par la chaîne de la texture choisie, ses transformations UV et son gain. Les six cas prédéfinis couvrent mip 0, mip intermédiaire, dernier mip, changement de texture, bords/clamp, wrap et gain nul. Chacun utilise les tailles 1×1, 2×3, 7×5, 16×16 et 31×17 : **30 images par validation**.

Ce profil place explicitement les UV sur une grille de **1/16 de texel du mip sélectionné**, via `CysfSampleGrid`. Cette opération fait partie du shader de démonstration :

```text
uv = (position.xy * inverse_extent) * uv_scale + uv_offset
grid = mip_dimensions * 16
uv = floor(uv * grid + 0.5) / grid
```

L'oracle CPU indépendant lit les quatre texels voisins du mip déclaré, applique l'adressage puis l'interpolation bilinéaire, le gain, le clamp positif de l'émissif et la conversion RGBA16F Direct3D vers zéro. Python vérifie les fichiers de lecture GPU, leurs empreintes, les paramètres et la couverture complète, avec la tolérance absolue 0.0001. Les canaux non finis provoquent un rejet.

Le premier essai avec une grille plus fine de 1/256 de texel a échoué sur le shader original NVIDIA. Ses lectures et sa DLL sont conservées dans les rapports 0.16 ; cet essai est exclu des qualifications positives. Le profil livré utilise la grille 1/16, dont les produits de poids bilinéaires sont représentables sur huit bits fractionnaires. Les règles de précision de l'échantillonnage sont décrites dans la [spécification Direct3D, section 7.18.16](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#7.18.16%20Texture%20Sampling%20Precision). Cela ne démontre pas la validité de coordonnées UV arbitraires sans cette grille.

## Format et intégration MCP/SDK

L'opération `unreal_capture` accepte `kind: material_mips_fixture`. Son paramètre optionnel `material_texture_inputs` suit le [schéma d'entrées mip v1](../cyshaderforge/schemas/unreal-material-mip-inputs-v1.schema.json), avec l'oracle `bilinear_mip_emissive_grid16_v1`. Les limites des cas sont celles du profil point, plus `lod`, entier entre 0 et le dernier niveau disponible. Un [exemple à trois cas](../../examples/unreal/material-mip-inputs.v1.json) est fourni.

Le [contexte mip v1](../cyshaderforge/schemas/unreal-material-mip-context-v1.schema.json) conserve les identités du matériau et des textures. Pour chaque dépendance, `texels_file` contient tous les niveaux RGBA16F little-endian, du plus grand au plus petit. `mip_layout` décrit chaque niveau avec `width`, `height` et **`offset` en octets**, relatif au début du fichier. Le fichier entier possède un SHA256 ; le vérificateur exige les offsets contigus et les dimensions attendues. Les sources des mips actifs dans Unreal doivent correspondre exactement aux octets capturés.

Les lots, leur reprise, les exports d'expériences et la mémoire des transformations utilisent ce même contexte. Les prompts et les exemples JSONL embarquent les texels complets en base64, leurs empreintes et le plan des mips. Ils restent exploitables après nettoyage du dossier de travail. Les observations de compilation ou de validation sont conservées sans score de gain positif ; aucun entraînement de modèle ni transfert de données n'est déclenché.

```powershell
runtime/python/Scripts/python.exe app/cysf.py unreal-capture material_mips_fixture `
  --engine C:/UnrealEngine/UE_5.5 `
  --host-project integrations/unreal/Host/ShaderForgeHost.uproject `
  --backend d3d12 --adapter 0 --destination data/my-mip-capture `
  --material-texture-inputs-file examples/unreal/material-mip-inputs.v1.json

runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py `
  --kind material_mips --adapter 0 --destination data/my-mip-qualification
```

Dans CyUI, onglet Unreal, le bouton **Préparer le matériau bilinéaire à mips explicites** prépare le profil. Le champ JSON texture permet de fournir des cas personnalisés ; vide, il utilise les six cas prédéfinis. La vue d'expérience expose chaque LOD, le nombre de mips, le filtre, l'adressage et les empreintes. Le verdict global conserve tous les cas même lorsqu'un filtre d'affichage est actif.

## Portée

La qualification exacte, les GPU et pilotes observés et les résultats des tests sont consignés dans le [rapport 0.16](../../data/reports/unreal016/VALIDATION.md). Le chemin natif est D3D12 sous Unreal 5.5.4 ; la lecture Vulkan Unreal reste à qualifier. Les LOD fractionnaires, le trilinear, les dérivées implicites, l'anisotropie, le sRGB, les textures compressées/virtuelles/cube/array et les scènes Material/Mesh arbitraires demandent encore leurs contrats et cas de test. Aucun temps GPU ni gain de performance n'est revendiqué par ce jalon.
