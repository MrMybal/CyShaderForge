# Pipelines ray tracing dédiés — 0.7


[Current user manual · English](../../Documentation/Documentation.html#/en/pipelines/ray-tracing) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/pipelines/ray-tracing)

Trois jalons ajoutent l’exécution des étapes dédiées : raygeneration/miss/closesthit sur triangles, anyhit et callable, puis intersection sur AABB. Les deux backends construisent leurs BLAS/TLAS, pipelines et shader tables natifs. Le cœur, l’historique et les transports CyToolsCore restent communs.

## Contrat de projet v2

Extrait du démonstrateur `app/demo/ray-pipelines/intersection/project.vulkan.cysf.json` :

```json
{
  "source": {
    "file": "intersection.hlsl", "entry": "Intersection",
    "profile": "lib_6_3", "stage": "intersection",
    "options": ["-O3"], "dependencies": ["common.hlsli"]
  },
  "pipeline": {
    "type": "raytracing", "payload_bytes": 16,
    "attribute_bytes": 8, "max_recursion": 1,
    "stages": {
      "raygeneration": {
        "file": "raygeneration.hlsl", "entry": "RayGeneration",
        "profile": "lib_6_3", "stage": "raygeneration",
        "options": ["-O3"], "dependencies": ["common.hlsli"]
      },
      "miss": {
        "file": "miss.hlsl", "entry": "Miss", "profile": "lib_6_3",
        "stage": "miss", "options": ["-O3"], "dependencies": ["common.hlsli"]
      },
      "closesthit": {
        "file": "closesthit.hlsl", "entry": "ClosestHit", "profile": "lib_6_3",
        "stage": "closesthit", "options": ["-O3"], "dependencies": ["common.hlsli"]
      }
    }
  }
}
```

Le fichier complet contient aussi les ressources, fixtures, oracles et paramètres de mesure obligatoires. `project.source` désigne l’étape modifiable. `pipeline.stages` contient uniquement les étapes liées ; un doublon de l’étape sélectionnée est refusé. Les étapes obligatoires sont raygeneration, miss et closesthit. Anyhit, intersection et callable sont facultatifs. Chaque source déclare son `stage`, un profil `lib_6_x` et un nom d’entrée unique ; `CysfHitGroup` est réservé.

Chaque module doit exposer une seule entrée ray tracing annotée. Utiliser des fichiers séparés, un include commun ou des définitions conditionnelles pour sélectionner le code. DXC SPIR-V conserve plusieurs entrées dans une bibliothèque malgré `-exports` : le worker vérifie le module effectivement produit. Les anciens projets `purpose=compile` peuvent toujours compiler une bibliothèque à plusieurs entrées, sans validation ni benchmark.

Les cas utilisent `elements: [width, height, depth]`, ou `[count,1,1]` par défaut. `count` dimensionne les buffers sans compte fixe. `groups` est refusé pour ces pipelines. Le démonstrateur utilise notamment une grille 5×3×5 pour 65 résultats, avec une garde dans raygeneration.

## Géométries et shader tables

Une ressource `acceleration_structure` contient des float3 consécutifs, en SRV, et des instances avec transformation 3×4, identifiant 24 bits et masque 8 bits. `geometry` vaut `triangles` par défaut : trois float3 par triangle, sans index. `geometry: "aabbs"` utilise deux float3 par primitive, minimum puis maximum, avec `count` pair. Les coordonnées doivent être finies et min ≤ max. Les transformations doivent rester inversibles après conversion float32.

`opaque` vaut true par défaut. Définir false pour déclencher anyhit. Un shader intersection exige des AABB ; toutes les scènes du pipeline doivent correspondre à son unique groupe de hit. Le démonstrateur procédural fournit un buffer de sphères et calcule analytiquement les intersections dans le shader.

Chaque scène possède un BLAS et un TLAS statiques, construits avant le chronométrage. Les instances partagent le BLAS. L’allocation de construction est limitée à 512 Mio par scène. Les shader tables contiennent une entrée raygeneration, une entrée miss, un groupe hit et au plus une entrée callable. Aucun argument local de root signature ni donnée locale de shader record n’est exposé. Les appels du shader doivent utiliser les indices de ces tables : dans les exemples, `TraceRay(...,0,0,0,...)` et `CallShader(0,...)`.

DXR crée un state object et récupère les identifiants de shaders ; Vulkan crée un pipeline KHR et récupère les handles des groupes. Les tailles, strides et alignements sont ceux de l’API et du GPU sélectionnés. Les descripteurs globaux utilisent les conventions du format v2.

Le projet fixe les budgets `payload_bytes` (4–4096), `attribute_bytes` (4–32) et `max_recursion` (1–8), soumis aux limites physiques. Vulkan vérifie aussi la forme et une taille conservatrice des payloads/attributs entre les modules : un payload par classe de stockage, types scalaires/vecteurs/structures/tableaux statiques compatibles. DXR valide les bibliothèques et la configuration du state object. Ces contrôles ne constituent pas une preuve de correction générale du shader.

## Validation et mesures

Les sorties UAV observables sont comparées à la référence et aux fichiers attendus, avec les règles numériques du projet. Les six démonstrateurs sélectionnent successivement chaque étape. Ils exercent hits, misses, masques 0/1/2/3, plusieurs instances, rayons inversés, bornes de distance, tailles 1/8/65 et dispatchs 1D/2D/3D. Anyhit élimine le premier triangle ; callable transmet un entier dans une structure dédiée de 4 octets et modifie aussi les résultats miss. Les sphères incluent un rayon qui part à l’intérieur. Les oracles CPU utilisent Möller–Trumbore ou une équation quadratique, indépendamment des builders GPU.

Les timestamps GPU entourent `DispatchRays` / `vkCmdTraceRaysKHR` et la terminaison des écritures. Construction des AS, création du pipeline et des shader tables, resets et transferts sont exclus. Leurs temps muraux sont conservés séparément. Chaque mesure conserve `ray_stages`, `shader_tables`, `acceleration_structures`, les dimensions, échantillons et identité matérielle. `threads=[0,0,0]` indique l’absence de groupe compute ; `dispatch_kind="rays"` identifie ce chemin.

Échauffement, répétitions et comparaisons alternées AB/BA utilisent l’orchestrateur existant. Des petits dispatchs peuvent être instables ou sous la résolution des timestamps ; ils ne justifient pas une affirmation de gain. Si les binaires de toutes les étapes liées sont identiques à la référence, les mesures brutes restent disponibles mais speedup/gain sont nuls au sens JSON (null), le classement les exclut des gains et la variante ne peut pas être sélectionnée automatiquement comme améliorée. Cette règle vaut aussi pour compute, raster et mesh.

La qualification conservée est décrite dans `data/reports/ray-pipelines/VALIDATION.md`.

## Utilisation et intégration

```powershell
.\app\scripts\demo.ps1 -Scenario ray-raygeneration -Backend d3d12 -Adapter 0
.\app\scripts\demo.ps1 -Scenario ray-anyhit -Backend vulkan -Adapter 0
.\app\scripts\demo.ps1 -Scenario ray-intersection -Backend vulkan -Adapter 1
```

Les mêmes projets sont disponibles dans le sélecteur CyUI. CLI, SDK et MCP utilisent `run`, `prepare`, `propose`/`candidate`, `inspect`, `select` et `export`. Une proposition ne modifie que la source sélectionnée. Toutes les étapes liées, includes, compilations DXIL/SPIR-V, fixtures, mesures et graphes sont conservés dans l’export ; le shader final fonctionne sans IA.

Le futur connecteur Unreal devra exporter les étapes liées et ce contexte, puis recompter les shaders, tables et ressources avec le RHI moteur. L’ABI autonome ne remplace pas directement celle d’un shader cooked. La validation dans des scènes représentatives reste nécessaire.

## Extensions restantes

Géométries indexées ou mises à jour dynamiquement, plusieurs géométries par BLAS, plusieurs hit groups/miss/callable records, données locales de shader records, compaction, dispatch indirect et fonctionnalités RT optionnelles. La qualification actuelle concerne les GPU Windows nommés dans les rapports ; Intel, ARM/Adreno/Quest et Unreal restent à qualifier ou à intégrer.

## Incident pilote reproduit pendant la qualification

Sur cette RTX 3090, pilote 610.47, Windows 10.0.19044 et backend DXR, un callable utilisant directement la structure mixte de résultat (trois uint et un float, 16 octets) échoue dans CreateStateObject avec DXGI_ERROR_DRIVER_INTERNAL_ERROR. Anyhit seul et un callable avec structure dédiée de 4 octets fonctionnent. Augmenter le budget/recursion ou compiler avec le DXC 1.9 installé n’a pas supprimé l’échec. Le même essai de création/dispatch a réussi sur l’iGPU AMD. Cela isole un cas observé sans établir une cause générale. Le démonstrateur qualifié utilise la structure dédiée ; le diagnostic, les anciennes sources et les conditions sont conservés dans data/reports/ray-pipelines/diagnostics/mixed-callable-dxr-nvidia/. Le support des payloads callable arbitraires sur ce pilote ne peut donc pas être affirmé.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.
