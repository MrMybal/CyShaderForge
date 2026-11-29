# Tableaux, compute multipasse et ray tracing inline — 0.6


[Current user manual · English](../../Documentation/Documentation.html#/en/pipelines/advanced) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/pipelines/advanced)

Les trois extensions utilisent le format v2, le même orchestrateur, les mêmes opérations CLI/MCP/SDK CyToolsCore et le même historique. Les exemples de `app/demo/advanced/` sont accessibles dans CyUI. Ils fournissent un original, une variante correcte, une variante incorrecte et des oracles CPU. Le rapport de qualification de cette version se trouve dans `data/reports/advanced/VALIDATION.md`.

## Tableaux de descripteurs à taille fixe

Un tableau HLSL comme `StructuredBuffer<uint> Inputs[3] : register(t0,space1)` est décrit par trois ressources nommées séparément. Chaque ressource a le même type, registre de base, espace et disposition, avec son propre `descriptor_array.index` et ses propres données :

```json
{"name":"Input0","type":"structured_buffer","kind":"srv","register":0,"space":1,"dtype":"uint32","descriptor_array":{"size":3,"index":0}}
```

Déclarer aussi Input1/index 1 et Input2/index 2. Les trois fixtures sont obligatoires dans chaque cas. La taille est de 2 à 32, le registre de base plus la taille ne dépasse pas 32. Tous les éléments doivent exister exactement une fois. Les noms sont uniques et les plages occupées ne peuvent pas se chevaucher avec une autre ressource. Les longueurs de buffers et les dimensions de textures peuvent varier, leur ABI shader doit rester identique. Les samplers ont chacun leur configuration de filtrage/adressage. Les constant buffers utilisent la même taille en octets dans le tableau. Le total reste limité à 64 ressources, puis aux limites du GPU.

D3D12 crée une plage contiguë du descripteur de base. Vulkan crée un binding avec `descriptorCount=size` et écrit chaque `dstArrayElement=index`. Le shader doit conserver la taille déclarée ; la réflexion refuse une transformation qui la modifie. Les index constants et dynamiquement uniformes sont pris en charge selon les fonctionnalités du device. Les indices non uniformes, tableaux non bornés et heaps bindless restent à implémenter. L’index doit rester dans la plage sur les fixtures ; ces essais ne prouvent pas l’absence d’accès hors limites pour toute entrée possible.

Les démonstrateurs `descriptor-buffers` et `descriptor-textures` couvrent SRV/UAV, tableaux de constant buffers et de samplers, plusieurs indices et tailles 1, 63, 65 et 257. La variante correcte passe numthreads de 64 à 32. Une erreur numérique et une taille de tableau incompatible sont rejetées avant benchmark.

## Chaînes de passes compute

```json
"pipeline": {
  "type": "compute_sequence",
  "selected_pass": "prepare",
  "passes": [
    {"name":"prepare"},
    {"name":"adjust","groups":[9,1,1],"source":{"file":"adjust.hlsl","entry":"middle","profile":"cs_6_0","options":["-O3"]}},
    {"name":"finish","elements":[257,1,1],"source":{"file":"finish.hlsl","entry":"finish","profile":"cs_6_0","options":["-O3"]}}
  ]
}
```

La source optimisée reste `project.source`. Seule la passe nommée par `selected_pass` omet son champ source. Les autres sources et dépendances font partie du bundle immuable et sont compilées/exportées avec l’original ou le candidat. Les noms uniques suivent le même alphabet que les noms de ressources. Le contrat accepte 2 à 16 passes compute, exécutées dans l’ordre du tableau.

Toutes les passes partagent les ressources, bindings et constantes du cas de test. Chaque passe peut préciser ses `groups` ou ses `elements`, jamais les deux ; sans précision elle reprend le domaine du cas. `elements` est converti en groupes à partir du numthreads propre à chaque artefact. Une modification du numthreads sélectionné respecte `allow_thread_group_change` et conserve les dimensions des autres passes.

Les allocations restent sur le GPU pendant toute la chaîne. Il n’y a aucune remise à zéro ni lecture CPU entre les passes. Les ressources UAV sont remises à leur fixture une fois avant chaque répétition complète. D3D12 utilise une barrière UAV globale ; Vulkan utilise une dépendance mémoire compute write vers compute read/write. Cette synchronisation conservatrice couvre les dépendances de buffers et de textures sans changer leurs vues. Les SRV restent en lecture seule ; une ressource intermédiaire lue et écrite doit être déclarée UAV dans toutes les passes concernées.

`samples_us` mesure la chaîne entière, incluant changements de pipeline, barrières et instrumentation par passe, avec deux bornes GPU. `pass_samples_us`, `pass_statistics`, `pass_threads` et `pass_groups` détaillent chaque passe. Les intervalles de passes ne sont pas destinés à être additionnés pour reconstruire le total, notamment avec le pipeline de timestamps Vulkan. Le classement et l’acceptation utilisent toujours le temps total apparié. Compilation, création des pipelines, remise à zéro, transferts et attente CPU restent hors de ce temps.

Les sorties comparées sont les valeurs finales de tous les UAV déclarés. Les exemples `sequence-buffer` et `sequence-texture` vérifient aussi le scratch intermédiaire dans son état final. Ils testent les domaines hérités, groups fixes et elements fixes, trois tailles de numthreads et quatre tailles d’entrée. Les snapshots entre passes, changements de bindings, aliasing, dispatch indirect et mélanges compute/raster restent des extensions futures.

## Ray tracing inline

Une ressource SRV `acceleration_structure` fournit une géométrie opaque, sans indices, dont chaque triplet de sommets forme un triangle. Les sommets sont des float3 serrés :

```json
{"name":"Scene","type":"acceleration_structure","kind":"srv","register":0,"space":1,
 "dtype":"float32","components":3,"count":6,
 "instances":[{"transform":[1,0,0,0,0,1,0,0,0,0,1,0],"id":7,"mask":255}]}
```

La fixture `buffers.Scene` contient ces six sommets, via `values` ou un fichier binaire little endian. `count` doit être un multiple de trois, au maximum 3 145 728 sommets. Les sommets doivent être finis. Le tableau instances contient 1 à 1 024 instances de cette même géométrie. Chaque transform est une matrice affine 3×4 en lignes, finie et inversible après conversion float32 ; id est un entier de 24 bits et mask un entier de 8 bits. Le culling des faces d’instance est désactivé. Les structures d’accélération ne peuvent pas être des UAV ou des tableaux de descripteurs dans ce contrat.

Les workers construisent un BLAS et un TLAS natifs avec la préférence fast trace, contrôlent les tailles d’allocation et les limites du GPU, puis terminent la construction avant les mesures shader. Le coût de préparation est compris dans `upload_wall_ms`, et les métadonnées `acceleration_structures` indiquent géométrie, instances, tailles et politique. Ce temps de préparation n’est pas présenté comme un temps GPU de construction séparé. Aucun binaire opaque de structure d’accélération n’est considéré portable : l’export conserve géométrie et transformations pour les reconstruire sur la carte cible.

Le shader utilise `RaytracingAccelerationStructure` et `RayQuery`. D3D12 exige DXR tier 1.1 et le profil shader adéquat (cs_6_5 dans le démonstrateur). Vulkan exige les fonctions acceleration structure, buffer device address et ray query, active les extensions nécessaires et utilise SPV_KHR_ray_query. Un GPU qui ne les expose pas est refusé explicitement. `capabilities.ray_query` est distinct de la compilation seule des bibliothèques lib_6_x.

Le démonstrateur `ray-query` est un compute shader. Il compare les impacts, masques 0/1/2/3, instances translatées, identifiants, primitives, distances et ratés avec un oracle CPU Möller–Trumbore, sur six fixtures. La tolérance ne concerne que les distances flottantes ; les champs entiers restent exacts. La qualification d’exécution porte sur ce chemin compute. La gestion des ressources est commune au raster, mais aucun cas RayQuery raster/mesh n’est qualifié dans cette livraison.

La version 0.7 ajoute les [pipelines dédiés](RAY_PIPELINES.md), anyhit/callable, intersection sur AABB et les shader tables natives. Géométries indexées, mises à jour dynamiques, plusieurs groupes de hit et compaction AS restent à ajouter. Ce jalon ne démontre aucun gain de frame Unreal ni de jeu packagé.

## Reproduction

```powershell
.\runtime\python\Scripts\python.exe app/scripts/make_advanced_demo.py
.\runtime\python\Scripts\cysf.exe run app/demo/advanced/sequence-buffer/project.vulkan.cysf.json --adapter 0
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Scenario sequence-buffer -Backend vulkan -Adapter 0
```

Pour la qualification complète, définir `CYSF_GPU_TEST=1`, `CYSF_TEST_BACKEND`, `CYSF_TEST_ADAPTER` et `CYSF_EXTENDED_DEBUG=1`, puis lancer `python -m pytest app/tests/test_advanced.py -q --basetemp NOUVEAU_DOSSIER --junitxml RAPPORT.xml`. Créer le parent du dossier de test auparavant. Pour Vulkan debug, configurer VK_LAYER_PATH et VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT. Le script `qualify_advanced.py` conserve les exports et vérifie leurs empreintes, l’environnement exact et les échantillons bruts.

Les variables VK_LAYER_ENABLES et VK_LAYER_DISABLES font partie de l’empreinte Vulkan : changer les règles de validation invalide la reprise de mesures dans le même environnement.

Les anciennes expériences restent consultables et exportables ; après changement de worker ou du cœur, créer une nouvelle expérience pour de nouvelles mesures. Les variantes intermédiaires restent dans le graphe. Les exports incluent les trois artefacts liés d’une séquence et ses sources, les fixtures, oracles, rapports, mesures et SQLite. Les connecteurs hôtes doivent reconstruire le contexte décrit et revalider les scènes concernées.

Références API : [descripteurs Vulkan](https://docs.vulkan.org/spec/latest/chapters/descriptorsets.html), [structures d’accélération Vulkan](https://docs.vulkan.org/spec/latest/chapters/accelstructures.html), [spécification DXR](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html), [Shader Model 6.5](https://microsoft.github.io/DirectX-Specs/d3d/HLSL_ShaderModel6_5.html).

## Traçabilité du correctif de détection

Après les vingt cycles de qualification, des détections DirectX valides ont duré 19 à 29 secondes sur ce poste. Le délai de 20 secondes a été remplacé par celui du worker : 60 secondes par défaut, borné à 20..120. Les deux fichiers backend Python concernés et leur diff sont conservés dans data/reports/advanced/qualified-core/. Les sources exactes de la matrice restent sous cyshaderforge/ avec leur empreinte d’origine ; les anciens environnements ne sont jamais réécrits. Les workers natifs et les compilateurs n’ont pas changé. Le collecteur vérifie ce diff précis et refuse toute autre divergence. Les régressions CPU et MCP/GPU du correctif utilisent le cœur livré. Les changements ultérieurs nécessitent une nouvelle qualification.
