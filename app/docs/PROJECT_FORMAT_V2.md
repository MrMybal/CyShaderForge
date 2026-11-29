# Projet portable v2 : ressources et pipelines


[Current user manual · English](../../Documentation/Documentation.html#/en/project-format/v2) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/project-format/v2)

`schemaVersion: 2` sélectionne [project-v2.schema.json](../cyshaderforge/schemas/project-v2.schema.json). Le format v1 reste strictement accepté sans conversion. La description générale de l’historique, des tests, contraintes et exports reste celle du [format v1](PROJECT_FORMAT.md).

When an original shader already uses `rcp`, `rsqrt` or `mad`, keep
`allow_approximation: false` and explicitly list its unchanged calls under
`constraints.preserved_intrinsic_calls`, for example `["rsqrt(max(dot(v,v),1e-8))"]`.
Only those exact expressions and their listed multiplicities are permitted; changing an
argument or adding a call is rejected. Whitespace/comments are ignored for this check.
This preserves existing source operations without authorizing new approximations.
Comments and quoted metadata do not count as numeric type declarations or intrinsic calls.
These checks supplement GPU comparisons and do not prove semantic equivalence.

An original shader can retain its existing precision types with
`allow_precision_change: false` and `constraints.preserved_precision_uses`.
Entries identify a declaration's type/name (`"min16float3 normal"`), a cast
(`"(min16float3)"`) or a complete constructor (`"min16float3(0,0,1)"`).
Changing that expression or increasing its occurrence count is rejected. Vector
and matrix precision types are checked too. These bounded allowances preserve
existing source uses; they do not prove that a transformation preserves precision.
GPU validation remains required. Original reference outputs also obey the
nonfinite policy in every test, including cases excluded from benchmarking.

## Ressources

Chaque ressource précise `name`, `type`, `kind`, `register` et éventuellement `space` (0 par défaut, 0 à 7). Registres 0 à 31. Les couples kind/space/register sont uniques. `tests[].buffers` initialise chaque ressource de données ; les samplers ne prennent pas de fixture. Le nombre de bindings est limité à 64, avec des limites inférieures possibles sur le GPU.

| `type` | `kind` | Layout |
|---|---|---|
| `structured_buffer` | srv/uav | dtype, components (1 à 4), count facultatif |
| `byte_address_buffer` | srv/uav | Mots uint32, accès shader en octets |
| `typed_buffer` | srv/uav | Composantes float32/int32/uint32, 1/2/4 composantes |
| `constant_buffer` | cbv | byte_size multiple de 16 ; fixtures de DWORDs ou fichier binaire |
| `texture` | srv/uav | dimension, extent, format, layers, mip_levels |
| `sampler` | sampler | filter point/linear, address clamp/repeat/mirror, min_lod/max_lod |
| `vertex_buffer` | vertex | Slot dans register, dtype struct avec stride/champs |
| `index_buffer` | index | dtype uint16/uint32, count |

`count` peut être propre à une ressource ; sinon il vaut le count du cas. Les tailles des textures et constant buffers découlent de leur propre description. Les limites mémoire et tailles de fichiers sont vérifiées. Les fixtures scalaires/vectorielles peuvent être des valeurs plates ou des tableaux de vecteurs. Pour une structure, fournir des objets dont les clés correspondent exactement aux champs. Les fichiers binaires sont little-endian et doivent avoir exactement la taille attendue.

Exemple de structure portable :

```json
{
  "name":"Output", "type":"structured_buffer", "kind":"uav", "register":0,
  "dtype":"struct", "stride":16,
  "fields":[
    {"name":"position", "dtype":"float32", "components":2, "offset":0},
    {"name":"id", "dtype":"uint32", "offset":8},
    {"name":"weight", "dtype":"float32", "offset":12}
  ]
}
```

Les offsets/stride sont contrôlés contre l’artefact compilé. Vulkan active scalarBlockLayout lorsqu’il est disponible et compile les projets v2 avec `-fvk-use-dx-layout` pour conserver le layout HLSL, notamment les tableaux de float3 de stride 12. Le support est interrogé sur le GPU et enregistré ; sans cette fonctionnalité, le layout Vulkan par défaut est utilisé et toute discordance avec le contrat est refusée. Aucun transcodage caché des fixtures n’est effectué. Les types 16/64 bits restent soumis aux contraintes de précision, au profil/options DXC et aux fonctionnalités du GPU. Les oracles et tolérances sont appliqués à chaque champ et composante ; le padding des structures est ignoré.

## Textures et samplers

`extent: [width,height,depth]`, `dimension: 1d|2d|3d|cube`, `layers` et `mip_levels` décrivent la ressource. Une cube map a six faces carrées par cube ; les tableaux de cubes utilisent un multiple de six layers. Les vues writable utilisent un mip et les cubes writable ne sont pas encore acceptés. Les buffers de fixture sont **serrés**, dans l’ordre layer puis mip, x le plus rapide, puis y et z. Les pitches d’upload/readback API sont gérés par le worker et ne contaminent pas la comparaison.

Exemple : `app/demo/resources/texture-2d/project.vulkan.cysf.json`. L’exemple `sampler` exerce SampleLevel avec filtrage linéaire et coordonnées de centres de texels. Les formats normalisés sont stockés et comparés sous forme de leurs entiers encodés ; les tolérances flottantes ne changent pas cette comparaison entière. Pour une métrique perceptuelle ou linéarisée, une règle supplémentaire devra être ajoutée.

Vulkan utilise `space -> set`, `tN -> N`, `uN -> 32+N`, `bN -> 64+N`, `sN -> 96+N`. D3D12 conserve les registres HLSL et espaces. Le nombre de sets doit respecter maxBoundDescriptorSets du GPU. Les constantes du projet occupent b0/space0 ; elles ne peuvent coexister avec une ressource CBV au même emplacement.

## Pipeline graphique

`source` est l’étape sélectionnée pour l’optimisation. `pipeline.type: graphics` fournit les autres étapes dans `stages`, la cible `target`, les paramètres `draw` et les `attributes` optionnels. Le profil de chaque étape doit correspondre à son nom. Un pipeline classique requiert vertex et pixel. Hull et domain sont fournis ensemble avec `topology: patch_list` et `patch_control_points`. Depuis 0.5, un pipeline mesh requiert mesh et pixel, avec amplification facultatif.

```json
"pipeline": {
  "type":"graphics",
  "stages":{"vertex":{"file":"vertex.hlsl","entry":"main","profile":"vs_6_0","options":["-O3"]}},
  "target":{"name":"Frame","format":"rgba32_float","extent":[16,8]},
  "draw":{"vertex_count":3,"instance_count":1,"topology":"triangle_list"},
  "attributes":[]
}
```

Ici source est un pixel shader. Les fixtures de tests initialisent les ressources ; `expected.Frame` désigne l’oracle image. Les UAV éventuels sont aussi comparés. Les attributs de sommets précisent semantic/semantic_index, location Vulkan, slot, format, offset et per_instance. Un dessin indexé fournit exactement un index_buffer et `draw.index_count`. Les topologies actuelles sont triangle_list, line_list, point_list, patch_list. Les signatures des étapes liées et les règles du pipeline sont contrôlées par la compilation/création du pipeline ; les shaders doivent respecter leurs conventions de portée et de couverture.

Exemples complets : `app/demo/graphics/` contient pixel, vertex, geometry, hull, domain, textured et indexed pour les deux backends. Les exports contiennent shader.dxil/spv et les artefacts de toutes les étapes dans pipeline/, avec leurs sources et le graphe reprenable.

## États raster ajoutés en 0.4

`target` reste accepté. Pour MRT, utiliser **soit** `target`, **soit** `targets` (1 à 8 éléments). L'indice dans `targets` correspond à SV_TargetN / location N. Toutes les cibles ont le même extent. Chaque cible fournit un nom unique, un format, un clear facultatif de quatre valeurs (zéro par défaut) et un état `blend` facultatif. Les sorties sont des images serrées, ligne par ligne, sans padding API. Les entiers sont comparés exactement, y compris les formats normalisés dans leur encodage entier. Le budget cumulé des attachments et résolutions est limité à 512 MiB ; les limites physiques et chaque combinaison format/usage/samples sont contrôlées dans le worker.

```json
"pipeline": {
  "type":"graphics",
  "stages":{"vertex":{"file":"vertex.hlsl","entry":"main","profile":"vs_6_0","options":["-O3"]}},
  "targets":[
    {"name":"Color","format":"rgba32_float","extent":[16,8]},
    {"name":"Aux","format":"rgba32_float","extent":[16,8],"clear":[0.25,0.5,0.75,1],
     "blend":{"enable":true,"src_color":"src_alpha","dst_color":"one_minus_src_alpha"}}
  ],
  "depth_stencil":{"format":"d32_float_s8_uint","depth_compare":"less",
    "depth_output":"Depth","stencil_output":"Stencil"},
  "samples":1,
  "draw":{"vertex_count":3,"topology":"triangle_list"}
}
```

`tests[].expected` doit couvrir toutes les sorties demandées lorsqu'un oracle est fourni : UAV, chaque cible couleur et les sorties profondeur/stencil nommées. Les valeurs depth sont float32 little-endian ; stencil est uint8. Sans `depth_output`/`stencil_output`, ces attachments participent au rendu mais leur contenu n'est pas comparé directement ; le rapport conserve les sorties réellement vérifiées. SV_Depth / SV_DepthLessEqual / SV_DepthGreaterEqual nécessitent un attachment depth. L'export de référence stencil par le shader (`SV_StencilRef`) n'est pas activé ; `stencil_reference` configure la référence fixe du pipeline.

| État | Champs et valeurs par défaut |
|---|---|
| Blending par cible | enable=false, src_color=one, dst_color=zero, color_op=add ; src_alpha=one, dst_alpha=zero, alpha_op=add ; write_mask="rgba" |
| Facteurs couleur | zero, one, src_color, one_minus_src_color, dst_color, one_minus_dst_color, src_alpha, one_minus_src_alpha, dst_alpha, one_minus_dst_alpha, constant, one_minus_constant, src_alpha_saturate |
| Facteurs alpha | zero, one, src_alpha, one_minus_src_alpha, dst_alpha, one_minus_dst_alpha, constant, one_minus_constant |
| Opérations de blend | add, subtract, reverse_subtract, min, max |
| Constantes de blend | pipeline.blend_constants=[0,0,0,0] ; constant emploie chaque canal, et le canal alpha pour l'équation alpha |
| Profondeur | format=d32_float ou d32_float_s8_uint ; depth_test=true, depth_write=true, depth_compare=less, clear_depth=1 |
| Stencil | stencil_test=false, clear_stencil=0, stencil_reference=0, stencil_read_mask=255, stencil_write_mask=255 ; front/back indépendants |
| Face stencil | compare=always, fail=keep, depth_fail=keep, pass=keep |
| Comparaisons | never, less, equal, less_equal, greater, not_equal, greater_equal, always |
| Opérations stencil | keep, zero, replace, increment_clamp, decrement_clamp, invert, increment_wrap, decrement_wrap |
| Multisampling | pipeline.samples=1, 2, 4 ou 8 ; alpha_to_coverage=false ; support vérifié sur le GPU pour chaque format |

Les cibles entières refusent le blending. Le clear entier doit tenir dans son type et dans la plage d'entiers exactement représentable en float32 (±16777216), car D3D12 ClearRenderTargetView prend des floats. `write_mask` contient un sous-ensemble sans doublon de rgba ; une chaîne vide interdit les écritures couleur. Depth désactivé ne produit aucune écriture de profondeur, même si depth_write=true. Les états stencil nécessitent le format avec stencil.

MSAA résout les couleurs après le dernier draw vers une image simple échantillon, puis compare cette image. Les tests depth/stencil peuvent fonctionner avec MSAA, mais **les lectures depth/stencil MSAA ne sont pas implémentées** : demander ces sorties avec samples>1 est refusé avant lancement. La résolution couleur est exclue de `samples_us` ; `resolve_wall_ms` enregistre séparément son temps mural CPU avec soumission/attente, et ne constitue pas un timestamp GPU de résolution. La mesure GPU porte sur le draw/passe et la terminaison des écritures shader, couleur et profondeur. Clears, réinitialisations, création de pipeline, compilation et transferts sont séparés. Un gain de draw ne prouve donc pas un gain pour une frame intégrant d'autres passes/résolutions.

Exemples : mrt (huit cibles, dernière entière), mrt-blend, blend, write-mask, depth, depth-no-write, depth-greater, depth-export, stencil, stencil-fail, stencil-depth-fail, msaa, msaa-depth, alpha-coverage. Les oracles utilisent des constantes et fractions binaires exactes. La scène MSAA remplit la cible ; elle vérifie le parcours de résolution et ne caractérise pas la qualité d'antialiasing sur les bords.

Les mappings s'appuient sur les contrats [D3D12 de copie des plans depth/stencil](https://microsoft.github.io/DirectX-Specs/d3d/PlanarDepthStencilDDISpec.html) et [Vulkan de multisampling](https://github.khronos.org/Vulkan-Site/samples/latest/samples/performance/msaa/README.html). Les deux backends partagent le projet et les oracles, avec leurs ressources et synchronisations propres.

## Stabilité des mesures

Deux champs facultatifs de `benchmark` ne s'appliquent qu'aux exécutions mesurées :

- `stable_power_state` (D3D12 bureau) : `ID3D12Device::SetStablePowerState` dans le worker. Il est refusé avant tout lancement si le mode développeur Windows est désactivé, car D3D12 retirerait le périphérique. Il est refusé aussi en Vulkan.
- `device_performance_levels` (Android/Quest) : niveaux CPU/GPU demandés puis restaurés ; voir [QUEST.md](QUEST.md#requested-performance-levels).

## Compilation sans replay

`purpose: compile` permet tests et benchmark.cases vides. `cysf compile PROJET --destination NOUVEAU_DOSSIER` compile le shader ou le pipeline, sauvegarde les diagnostics et l’environnement et retourne `scope: compilation_only`, `validated: false`, `benchmarked: false`. `run` refuse ce projet. Aucune variante validée ou classement n’est créé.

Les profils cs/vs/ps/gs/hs/ds/ms/as/lib sont acceptés selon DXC. `lib` n’utilise pas -E et expose les fonctions annotées shader ; les fixtures de `app/demo/compile/` vérifient mesh, amplification et bibliothèque ray tracing. Une réussite de compilation n’implique pas que le GPU puisse exécuter ces fonctionnalités. Voir [SUPPORT_MATRIX.md](SUPPORT_MATRIX.md).

## Mesh et amplification : replay 0.5

Les étapes `mesh`, `amplification` et `pixel` se décrivent comme les autres sources : fichier, entry, profile, options, definitions, dependencies. Mesh et pixel sont requis ; amplification est facultatif. Les étapes vertex/geometry/hull/domain et les entrées IA vertex/index/attributes ne peuvent pas être mélangées avec ce chemin. Les entrées géométriques sont des SRV/CBV/textures explicitement décrits et chargés par le shader.

Exemple dont `source` est le mesh shader :

```json
"pipeline": {
  "type":"graphics",
  "stages":{
    "amplification":{"file":"amplification.hlsl","entry":"main","profile":"as_6_5","options":["-O3"],"dependencies":["common.hlsli"]},
    "pixel":{"file":"pixel.hlsl","entry":"main","profile":"ps_6_5","options":["-O3"],"dependencies":["common.hlsli"]}
  },
  "target":{"name":"Frame","format":"rgba32_float","extent":[16,8]},
  "draw":{"mesh_groups":[2,1,1]}
}
```

`mesh_groups` contient trois entiers non négatifs. Ils correspondent aux groupes lancés par **l’API**, donc aux groupes amplification si cette étape est présente, sinon aux groupes mesh. Les groupes enfants émis dynamiquement par amplification ne sont pas comptés par ce champ. Les autres champs de draw (vertex_count, topology, etc.) sont exclus pour mesh. La topologie produite est déclarée dans le shader. Les cibles, blending, profondeur/stencil, MSAA et transferts reprennent le même contrat raster. La qualification 0.5 porte sur des triangles, un seul viewport et des dispatchs directs ; indirect, multiview et shading rate restent hors de cette qualification.

DirectX 12 interroge MeshShaderTier, requiert Shader Model 6.5 pour les fixtures et utilise ID3D12Device2/CreatePipelineState avec un stream MS/AS/PS, puis ID3D12GraphicsCommandList6/DispatchMesh. Les contrôles actuels imposent chaque dimension <=65535 et un produit <2^22, numthreads <=128 invocations et les contrôles du compilateur/runtime. L’Agility SDK et les dimensions 1D augmentées ne sont pas activés. Le worker lit aussi le [préfixe documenté PSV0 DXIL](https://microsoft.github.io/hlsl-specs/proposals/0012-psv0-entry-name/), avec contrôles de taille, pour contrôler la présence/taille des payloads, le shared memory mesh et sa topologie ; il refuse explicitement un payload mesh sans amplification et les tailles liées différentes. Les informations sont conservées dans stage_interfaces des mesures. Ce contrôle ne dépend pas du comportement de validation du runtime installé.

Vulkan requiert **VK_EXT_mesh_shader** ; VK_NV_mesh_shader seul ne suffit pas. Les fonctionnalités meshShader/taskShader et les limites de groupes, invocations, shared memory, payload et sorties sont interrogées/enregistrées. Seules meshShader/taskShader sont activées dans cette extension ; mesh queries, multiview et primitive shading rate ne sont pas activés. Les signatures structurelles des payloads task/mesh sont comparées avant création du pipeline. L’estimation des allocations shared/payload/output est conservatrice ; les sorties sont arrondies à la plus grande granularité vertex/primitive du GPU et les indices sont comptés aussi ; un layout qui dépasse ces contrôles est refusé. Les autres capacités SPIR-V et les formats restent soumis aux contrôles existants.

Les attributs utilisateur par primitive nécessitent aussi leur décoration côté pixel sous Vulkan. Le DXC fixé dans ce dépôt n’implémente pas `[[vk::perprimitive]]` : l’exemple emploie sous `__spirv__` les attributs explicites `vk::ext_decorate(5271)`, `vk::ext_extension("SPV_EXT_mesh_shader")` et `vk::ext_capability(5283)`. Ils disparaissent à la compilation DXIL. Voir [le suivi DXC de cette interface](https://github.com/microsoft/DirectXShaderCompiler/issues/6862). Une compilation qui ignore un attribut ne constitue pas une preuve de liaison correcte.

`threads` dans la validation correspond à l’étape sélectionnée pour l’optimisation ; `stage_threads` dans les mesures conserve les tailles mesh et amplification. La contrainte allow_thread_group_change s’applique aussi à ces étapes. Les stratégies shared_memory, work_partition et thread_groups peuvent être préparées par MCP/SDK pour compute, mesh et amplification. Les shaders liés et le contexte restent immuables.

Exemples dans app/demo/mesh/ : mesh, amplification, mesh-grid, amplification-grid, mesh-resources, amplification-resources, mesh-primitive, mesh-msaa-depth, mesh-empty. Plusieurs couleurs/cas et les sorties sans géométrie ont des oracles CPU ; les compteurs UAV vérifient aussi les réinitialisations entre répétitions. Les candidats passent numthreads de 32 à 16. Cette qualification ne garantit aucun gain pour une autre charge.

Un delta de timestamp GPU **nul** est conservé comme tel, signalé under_resolution et instable. Si une paire est concernée, comparable=false, speedup/gain_fraction=null, improved=false. Le classement affiche performance_comparable=false et minimum_case_gain=null ; aucune division par zéro ni accélération artificielle n’est produite. Un temps sous la résolution mesurable ne devient pas une preuve de coût nul. Les valeurs négatives/non finies et les listes vides restent invalides.

Les limites et mappings suivent les contrats [DirectX mesh](https://microsoft.github.io/DirectX-Specs/d3d/MeshShader.html), [limites de dispatch DirectX](https://microsoft.github.io/DirectX-Specs/d3d/D3D12IncreasedDispatchDimension.html) et [Vulkan EXT mesh](https://docs.vulkan.org/features/latest/features/proposals/VK_EXT_mesh_shader.html). Les cas effectivement vérifiés et les empreintes sont conservés dans data/reports/mesh/.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.
