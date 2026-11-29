# Géométries indexées et shader tables — 0.8


[Current user manual · English](../../Documentation/Documentation.html#/en/pipelines/ray-tracing) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/pipelines/ray-tracing)

Trois jalons étendent le replay autonome DXR/Vulkan : indices de triangles uint16/uint32, plusieurs bibliothèques et enregistrements de shaders, puis données locales par enregistrement. Le format v2 reste additif : les projets ray tracing 0.7 à `pipeline.stages` restent acceptés. Les historiques existants conservent leur identité ; un changement de cœur ou de worker exige une nouvelle expérience.

## Indices de triangles

Une ressource `acceleration_structure` peut déclarer `indices: "Indices"`. Cette référence désigne une ressource `index_buffer`, `kind: "index"`, de scalaires uint16 ou uint32, avec un `count` fixe multiple de trois. Ses données font partie des fixtures habituelles du cas, par fichier ou valeurs JSON. Le `count` de l’AS indique alors le nombre de sommets float3, sans obligation d’être multiple de trois.

```json
[
  {
    "name": "Scene", "type": "acceleration_structure", "kind": "srv",
    "register": 0, "space": 1, "dtype": "float32", "components": 3,
    "count": 4, "indices": "Indices",
    "instances": [{"transform": [1,0,0,0, 0,1,0,0, 0,0,1,0], "id": 7, "mask": 1}]
  },
  {"name": "Indices", "type": "index_buffer", "kind": "index", "register": 0, "dtype": "uint16", "count": 6}
]
```

Les indices sont vérifiés avant l’exécution : référence existante, type, longueur, triplets et chaque index strictement inférieur au nombre de sommets. Le worker répète les contrôles de bornes avant de construire l’AS. Chaque backend utilise son format natif 16/32 bits. Dans un projet ray tracing, ce buffer fournit les indices de construction de l’AS ; il n’est pas une entrée IA de rasterisation ni un nouveau descripteur shader. Les AABB ne peuvent pas déclarer d’indices.

## Bibliothèques nommées et tables

Pour plusieurs fonctions d’une même étape, utiliser `pipeline.shaders` et `pipeline.selected_shader`. La source modifiable reste `project.source`, identifiée par `selected_shader` ; elle est omise du dictionnaire `shaders`. Chaque source déclare son `stage` réel et son entrée `lib_6_x`. Les noms d’entrée doivent être uniques. Chaque module compile une seule fonction ray tracing annotée, comme dans la 0.7.

Le projet complet [multi-record](../demo/ray-scenes/multi-record/project.vulkan.cysf.json) contient sept bibliothèques : un raygeneration, deux closesthit, deux miss et deux callable. Extrait des tables :

```json
{
  "raygeneration": {"shader": "generate"},
  "miss": [{"shader": "missA"}, {"shader": "missB"}],
  "hit_groups": [
    {"name": "surfaceA", "closesthit": "closestA"},
    {"name": "surfaceB", "closesthit": "closestB"}
  ],
  "hit": [
    {"group": "surfaceA"}, {"group": "surfaceB"},
    {"group": "surfaceA"}, {"group": "surfaceB"},
    {"group": "surfaceA"}, {"group": "surfaceB"}
  ],
  "callable": [{"shader": "callA"}, {"shader": "callB"}]
}
```

Un groupe de hit peut aussi référencer `anyhit` et `intersection`. Toutes ses fonctions doivent avoir l’étape attendue. Les groupes doivent correspondre au type de géométrie du projet : triangles, ou AABB avec intersection. Le contrat reste limité à une géométrie par BLAS et un type de géométrie commun aux scènes du pipeline. Les références absentes, doublons de groupe, bibliothèques non référencées et noms réservés sont refusés.

Les limites du contrat sont : 32 bibliothèques, 32 groupes de hit, 64 enregistrements hit, 32 miss, 32 callable et un raygeneration. Le constructeur respecte aussi les limites physiques et les alignements de l’API. Plusieurs enregistrements peuvent réutiliser le même groupe ou shader.

Chaque instance peut fournir `sbt_offset`, nul par défaut, qui devient sa contribution à l’index de la table hit. Il doit rester inférieur à sa taille. Le shader fournit les autres contributions via `TraceRay` et choisit les entrées miss/callable. Avec une seule géométrie, les exemples utilisent `TraceRay(..., rayType, 0, rayType, ...)`, `CallShader(rayType, ...)` et `rayType = Which & 1`. Les offsets d’instances 0/2/4 sélectionnent les six enregistrements. Le masque 7 rend les trois instances observables.

Le moteur vérifie les références et offsets décrits par le projet. Les indices calculés dans un HLSL arbitraire doivent eux aussi rester dans les tables ; le projet ne constitue pas une preuve statique de toutes les branches du shader. Les rapports listent les cas réellement exécutés.

## Données locales d’un enregistrement

Le projet [record-data](../demo/ray-scenes/record-data/project.vulkan.cysf.json) ajoute :

```json
"local_constants": {"register": 31, "space": 7, "count": 4}
```

Chaque enregistrement raygeneration, miss, hit et callable doit alors fournir `constants`, exactement `count` entiers uint32. Par exemple : `{"group":"surfaceB","constants":[20,21,22,23]}`. Ces valeurs sont immuables dans l’expérience ; une proposition modifie uniquement la source sélectionnée. Le budget maximal est de 32 DWORD par enregistrement. Aucun handle, adresse GPU ou descripteur local n’est accepté.

Le même HLSL peut déclarer :

```hlsl
#ifdef __spirv__
[[vk::shader_record_ext]]
#endif
cbuffer LocalData : register(b31, space7) {
    uint LocalTag;
    uint LocalSalt;
    uint LocalThird;
    uint LocalFourth;
}
```

DXR fournit ces données par une local root signature de constantes, associée aux exports concernés et aux groupes de hit. Vulkan utilise `ShaderRecordBufferKHR`, après le handle du groupe dans la SBT. Le binding local est distinct des ressources globales ; son chevauchement avec b0 ou un cbuffer global est refusé. Les champs doivent être des uint32 scalaires/vecteurs, plats et denses, sans tableau, structure imbriquée ni trou de packing. Le budget doit couvrir le bloc réfléchi ; quatre DWORD conviennent au bloc de l’exemple. Les types et offsets sont contrôlés sur les modules compilés, et un changement uint→float est rejeté malgré sa taille identique.

Les tailles/alignements du handle, de la table et des records proviennent du backend et du GPU. Les valeurs locales, groupes et références sont conservés dans `shader_tables.layout` des mesures, puis reconstruits sur le device choisi. Les identifiants opaques natifs ne sont pas réutilisés sur une autre carte.

## Mesures, export et intégration

Le chronométrage conserve la portée 0.7 : dispatch ray et terminaison des écritures, avec échauffement et comparaisons AB/BA. AS, indices, préparation des shader tables, compilation, création du pipeline et transferts sont préparés en dehors de l’intervalle GPU. Les rapports conservent les temps séparés, les formats d’indices, le nombre de primitives, les tables et les constantes locales.

L’export conserve chaque bibliothèque sous son identifiant dans `pipeline/`, les sources liées, fixtures, oracles, modifications et historique. CLI, CyToolsCore MCP/SDK et CyUI utilisent le même cœur. Un shader exporté ne dépend pas de l’IA à l’exécution. Un connecteur Unreal devra reconstruire les tables et bindings avec le RHI moteur, et revalider dans l’hôte.

```powershell
.\app\scripts\demo.ps1 -Scenario indexed-uint16 -Backend d3d12 -Adapter 0
.\app\scripts\demo.ps1 -Scenario multi-record -Backend vulkan -Adapter 0
.\app\scripts\demo.ps1 -Scenario record-data -Backend vulkan -Adapter 1
```

Les données et oracles indépendants de Möller–Trumbore sont générés par `app/scripts/make_ray_scene_demo.py`. Les deux projets indexés vérifient six cas chacun ; les deux projets à tables multiples vérifient douze cas chacun, avec les deux types de rayon, les six enregistrements hit, les deux miss/callable, trois instances, les masques, directions inversées et bornes de distance. Les quatre mots locaux participent au résultat attendu. Les variantes correctes de contrôle produisent des binaires identiques et restent exclues des gains ; les variantes numériques fausses et le changement d’ABI sont rejetés.

La [qualification 0.8](../../data/reports/ray-scenes/VALIDATION.md) précise les GPU, pilotes et essais retenus. Les géométries dynamiques, plusieurs géométries par BLAS, descripteurs locaux, tables non bornées, Unreal, Intel et ARM/Quest restent à étendre ou qualifier. La limite observée en 0.7 avec un payload callable mixte sur NVIDIA/DXR reste documentée dans [RAY_PIPELINES.md](RAY_PIPELINES.md) ; ce jalon utilise le payload callable dédié déjà qualifié.

Pour reproduire la qualification sur un GPU, après génération des exemples et compilation des workers :

```powershell
$env:CYSF_GPU_TEST='1'
$env:CYSF_EXTENDED_DEBUG='1'
$env:CYSF_TEST_BACKEND='vulkan' # ou d3d12
$env:CYSF_TEST_ADAPTER='0'     # indice retourné par devices pour ce backend
# Vulkan : une installation de VK_LAYER_KHRONOS_validation est nécessaire.
# Ce chemin correspond à la couche privée utilisée sur le poste de qualification :
$env:VK_LAYER_PATH=(Resolve-Path runtime/vulkan-validation-2026-11-04).Path
$env:VK_LAYER_ENABLES='VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT'
.\runtime\python\Scripts\python.exe -m pytest app/tests/test_ray_scene.py -m gpu -x -q `
  --basetemp=data/test-work/ma-qualification `
  --junitxml=data/reports/ma-qualification.xml
.\runtime\python\Scripts\python.exe app/scripts/qualify_ray_scenes.py `
  --backend vulkan --adapter 0 --pytest-root data/test-work/ma-qualification `
  --destination data/reports/ma-preuve
```

Sur un autre poste, adapter `VK_LAYER_PATH` au dossier du manifeste de la couche Khronos ; cette couche n’est pas nécessaire aux usages ordinaires sans `--debug`. Pour DirectX, les outils graphiques Windows doivent fournir la couche de débogage. Conserver le même environnement entre les tests et la collecte des preuves, et choisir de nouveaux dossiers à chaque qualification.

Références de conception : [spécification DXR](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html), [attribut shader record de DXC](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/SPIR-V.rst#shader-record-buffer), [tables de ray tracing Vulkan](https://docs.vulkan.org/spec/latest/chapters/raytracing.html#shader-binding-table).
