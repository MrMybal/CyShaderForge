# Unreal 0.12 : compilation ciblée et captures natives par lots


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal/targets) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal/targets)

Cette version sépare la **cible de compilation** du RHI de l’éditeur. Une capture Global Shader utilise maintenant `-nullrhi` et un format explicite. Elle prépare uniquement le job demandé avec les API Unreal `ShouldCompilePermutation`, `SetupCompileEnvironment`, `GlobalBeginCompileShader` et le préprocesseur natif. Elle ne construit plus le cache global d’un nouveau RHI pour préparer ce job. Le cœur Python conserve le contexte moteur opaque et reste indépendant des types Unreal.

Les paragraphes de cette page décrivent le jalon 0.12 qualifié sur **UE 5.5.4-40574608+++UE5+Release-5.5 / Windows x64**. Depuis, compilation/chargement du plugin et capture/compilation Global ont aussi été exercés sur UE 5.6–5.8 ; voir [la portée actuelle](UNREAL_VALIDATION.md). Cela ne qualifie pas automatiquement leurs scènes ou leur cook. L’exécution exige toujours les ressources, paramètres et états de pipeline du workload.

## Capture individuelle sans GPU

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$cli='./runtime/python/Scripts/cysf.exe'
$ue='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
& $cli unreal-capture global --shader-type FCysfSmokeCS --backend vulkan --feature-level sm6 --engine $ue --host-project $hostProject --destination data/ue-vulkan-target
& $cli unreal-import data/ue-vulkan-target --destination data/ue-experiment
```

Sans `--shader-format`, la cible est `PCD3D_SM6` pour D3D12 ou `SF_VULKAN_SM5` / `SF_VULKAN_SM6` pour Vulkan. Un `--shader-format` explicite prend la priorité, y compris pour Android. L’adaptateur GPU n’intervient pas dans cette capture. Le manifeste porte `capture_mode: explicit_target_null_rhi`, le format, la famille, l’étape et la permutation réellement préparés.

`unreal-capture catalog` renvoie également `shader_formats`, les formats annoncés par les modules compilateurs de l’installation. Cette liste ne garantit pas qu’une permutation s’applique, que tous les SDK externes nécessaires sont présents ou que le GPU pourra exécuter le résultat. L’applicabilité est vérifiée avant le prétraitement ; la compilation reste une vérification séparée.

Les actions `material`, `global_demo`, `material_demo` et `unreal-validate` utilisent toujours un RHI matériel. **La compilation Vulkan ciblée ne qualifie pas le replay Unreal/Vulkan** : son initialisation complète a atteint ses délais en 0.11. Aucun contournement des listes de shaders du moteur n’est utilisé.

## Sélections explicites

Le format public [unreal-selection-v1.schema.json](../cyshaderforge/schemas/unreal-selection-v1.schema.json) contient de 1 à 64 triplets distincts :

```json
{
  "schemaVersion": 1,
  "selections": [
    {"shader_type": "FScreenVS", "permutation": 0, "shader_format": "PCD3D_SM6"},
    {"shader_type": "FScreenPS", "permutation": 0, "shader_format": "SF_VULKAN_SM6"}
  ]
}
```

Les types proviennent du catalogue du **projet hôte chargé**, avec ses plugins actifs. Cette opération prépare les Global Shaders enregistrés et applicables, sans filtre fermé sur l’étape. Les autres familles exigent leurs contextes matériau/VF. Elle n’énumère pas automatiquement des milliers de permutations.

```powershell
& $cli unreal-capture-set examples/unreal-selection/selection.json --engine $ue --host-project $hostProject --destination data/ue-selection
& $cli unreal-jobs data/ue-selection/index.json
# Reprendre les ID de jobs renvoyés :
& $cli unreal-batch-create data/ue-selection/index.json ID_JOB_1 ID_JOB_2 --destination data/ue-batch
& $cli unreal-batch-run data/ue-batch --engine $ue --host-project $hostProject --max-jobs 1
& $cli unreal-batch-export data/ue-batch data/ue-batch-export
```

`unreal_capture_set` appelle le worker isolé et borné pour chaque sélection. L’index est sauvé après chaque résultat : les captures abouties restent utilisables si une sélection échoue ou si une échéance interrompt le parcours. `completed: true` indique que la liste a été parcourue, même avec des erreurs. Une interruption conserve `completed: false` ; relancer les sélections manquantes dans un **nouveau** dossier. Le lot de compilation des captures abouties possède son propre mécanisme de reprise.

Un shader inconnu, une permutation hors domaine ou un format absent restent des diagnostics dans `errors`. Une erreur de syntaxe d’une variante devient un résultat `rejected_compile` dans l’historique de son expérience.

## Index natif et extension des lots

Le format [unreal-capture-index-v1.schema.json](../cyshaderforge/schemas/unreal-capture-index-v1.schema.json) constitue la frontière pour un futur exporteur moteur :

```text
selection.json                   demandes explicites, empreinte dans l’index
catalog/catalog.json             types et formats de l’hôte
index.json                       engine_version, completed, captures[], errors[]
captures/0000/capture.json        chemin relatif + SHA-256 dans l’index
captures/0000/source.hlsl         source préparée par Unreal
captures/0000/job.bin             contexte compilateur natif
captures/0000/...                 fichiers déclarés et leurs empreintes
```

`captures[]` contient `file`, `sha256` et éventuellement `requested`. L’index natif accepte les captures de **toutes les familles et fréquences**, y compris celles des plugins. Le producteur actuel de sélections explicites prépare les Global Shaders. Pour Material/Mesh Material, l’index officiel de dumps 0.11 reste pris en charge. Un futur hook moteur pourra émettre directement ce nouvel index avec ses véritables jobs matériau.

L’inventaire vérifie les captures, leurs fichiers, le build moteur commun et les sélections demandées. L’identité d’un job natif dépend de sa sélection, de son `context_id` et de ses fichiers ; copier le même paquet conserve ses ID. Les entrées illisibles produisent des diagnostics. Les chemins sont confinés et le volume total est borné à 1 GiB.

Le lot v1 reçoit un champ facultatif `source_kind: native_capture`. Son `file` désigne alors `jobs/<id>/capture/capture.json`. La création copie **tous les fichiers déclarés de cette capture**. Le worker compile directement ce contexte sans reconstruire un dump. Les anciens lots suivent toujours `ImportDebug`. L’export conserve captures, tentatives, SQLite et checksums ; la reprise saute les compilations terminées. Reprendre dans une copie de l’export permet de préserver ses checksums initiaux.

`unreal_jobs` et `unreal_batch_inspect` renvoient `coverage.cells`, regroupées par **format / famille / étape**, avec les comptes et états observés. Ces cellules ne représentent pas toutes les permutations enregistrées et ne constituent pas une validation des sorties.

## CyUI et CyToolsCore

Dans **Unreal**, choisir un type du catalogue, une permutation et un format, puis l’ajouter à la sélection ciblée. Le bouton de capture prépare la liste sans GPU et charge son index pour **Lots Unreal**. Les tables affichent désormais le format cible pour distinguer deux compilations du même type. Diagnostics et couverture peuvent être dépliés. Cliquer un job traité ouvre son expérience.

L’opération MCP est `op_unreal_capture_set`, avec `parameters.selections` au même format que le tableau ci-dessus, `engine_root`, `host_project`, et les options `destination`, `worker_timeout`. Le SDK utilise `unreal_capture_set`. Inventaire, lots, préparation, propositions et exports partagent les contrats CyToolsCore. Exporter les captures utiles ou le lot **avant** `cy_finish_task` dans une session temporaire.

Les propositions compilées alimentent la mémoire comme `compile_only`, sans crédit de gain. Une erreur de syntaxe reste `rejected_compile`. L’export JSONL conserve sources, contraintes et preuves ; aucun modèle n’est entraîné.

## Android / Quest et limites

L’exemple [android-selection.json](../../examples/unreal-selection/android-selection.json) cible `SF_VULKAN_ES31_ANDROID` et `SF_VULKAN_SM5_ANDROID`. Il utilise le compilateur Unreal Windows pour ces plateformes. **Aucun casque ni GPU Snapdragon n’est connecté pour ces essais** : ils concernent capture et compilation, sans validation des sorties, compatibilité d’un appareil particulier, packaging Android ou mesures GPU sur Quest. Le plugin Editor fourni reste compilé pour l’hôte Windows.

Les `.uebin` demeurent des conteneurs Unreal avec leur contexte ; ils ne remplacent pas universellement les shaders d’un jeu packagé. Scènes représentatives Material/Mesh, validation des autres étapes, hook moteur compilé et cook réel restent distincts.

## Reproduction

```powershell
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_targets.py --destination data/reports/targets-new
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_targets.py --selection-file examples/unreal-selection/android-selection.json --destination data/reports/android-targets-new
```

Les dossiers doivent être neufs. `--capture-index` permet de qualifier un index existant dans un nouveau dossier sans réécrire ses captures. Voir [les preuves 0.12](../../data/reports/unreal012/VALIDATION.md) pour les sélections réellement vérifiées et leurs limites.
