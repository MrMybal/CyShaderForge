# Unreal 0.11 : workloads de validation et lots de compilation


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal/workloads) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal/workloads)

Depuis 0.19, le registre signale aussi le parcours [`unreal_scene_v1`](UNREAL_SCENES.md), lancé par une opération distincte avec une scène et une sonde obligatoire. Le Global compute du [module Runtime facultatif](UNREAL_COOK.md) possède son propre oracle contrôlé. Les validations CPU/GPU de ces parcours restent distinctes d’une mesure de performances et d’un essai du jeu cuit.

Depuis 0.13, le [registre d’adaptateurs](UNREAL_RASTER.md) couvre aussi les vertex/pixel Global et un Material contrôlé avec ses uniformes et son asset. Les reçus et limites compute décrits ici sont conservés.

Depuis 0.12, la [capture ciblée sans RHI](UNREAL_TARGETS.md) permet de compiler les jobs Vulkan sans initialiser leur cache global GPU. Les délais 0.11 décrits ici concernent l’ancien démarrage complet du RHI ; les workloads contrôlés de ce document restent à qualifier sur Vulkan. Le [profil UI Slate](UNREAL_UI_MATERIALS.md) dispose de preuves SM5/SM6 distinctes. Les lots acceptent aussi les index de captures natives.

Cette version ajoute trois parcours au plugin 0.9 et à la mémoire 0.10 : exécuter un artefact contrôlé dans le RHI d’Unreal, préparer/reprendre un ensemble de jobs observés, et utiliser ces résultats dans CyUI et CyToolsCore MCP/SDK. La première version moteur qualifiée reste UE **5.5.4-40574608**. Les adaptateurs 5.6–5.8 restent à qualifier.

## 1. Vérification de sorties dans l’hôte

`unreal_workloads` décrit les workloads disponibles et leur applicabilité à une capture. Le premier, `controlled_global_v1`, concerne uniquement `FCysfSmokeCS`, famille Global, étape compute, entrée `MainCS`. Une capture Material, Mesh Material, Niagara ou autre reste importable et compilable, mais exige son propre adaptateur et des données représentatives pour exécuter ses sorties. La présence d’un type au catalogue n’est pas une preuve de replay.

Le plugin crée le shader RHI depuis **l’artefact compilé de la variante sélectionnée**. Il n’exécute pas discrètement l’original à sa place. L’original est testé séparément avant la variante, sur le même backend et le même matériel identifié. Une formule CPU indépendante vérifie les valeurs entières. Les cas sont `Count = 0, 1, 63, 64, 65, 257, 4097`, avec dispatch `max(1, ceil(Count/64)),1,1`. Chaque buffer possède 64 valeurs de garde initialisées à `0xcdcdcdcd` ; elles doivent rester intactes.

```powershell
$ue='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
$cli='./runtime/python/Scripts/cysf.exe'
& $cli unreal-workloads --experiment data/ue-experiment
& $cli unreal-validate data/ue-experiment --variant ID_VARIANTE --engine $ue --host-project $hostProject --backend d3d12 --adapter 0
```

Compiler d’abord l’original et la proposition par `unreal-propose`. `--variant` omis utilise la sélection enregistrée, initialement l’original. Le format capturé impose le backend de replay : `PCD3D_SM6` pour D3D12, un format `VULKAN` pour Vulkan. La capture Vulkan accepte `--feature-level sm5` ou `sm6` ; le replay reprend le niveau du format capturé. Le projet hôte fourni déclare ces cibles. Un premier démarrage sur un nouveau RHI peut demander une longue compilation du cache global Unreal ; `--worker-timeout` accepte jusqu’à 1800 secondes. Un délai conserve ses diagnostics et n’est jamais un succès.

La qualification 0.11 du replay hôte porte sur D3D12/NVIDIA et AMD intégré. Les essais Unreal/Vulkan SM6 (300 puis 1800 secondes) et SM5 (600 secondes) ont atteint leur délai pendant le cache initial, avant capture et exécution de la variante. Ces chemins restent non qualifiés ; l’interface et `unreal_workloads` le signalent. Le backend Vulkan autonome possède ses propres qualifications antérieures.

Le conteneur compilateur d’Unreal peut être compressé. Depuis 0.11, le plugin le décompresse explicitement et étiquette l’artefact `uncompressed_rhi_shader_code_v1`. Les anciens artefacts sans cette étiquette sont refusés avant exécution. Pour les tester, importer leur capture dans une **nouvelle expérience**, puis recompiler avec le plugin 0.11. Les preuves historiques ne sont pas réécrites.

Chaque résultat est ajouté dans `variant.result.host_validations`, avec son propre ID, workload, demande d’adaptateur, référence testée, répertoire et empreintes. Les états sont `passed`, `rejected_outputs`, `error`. Le statut `compiled` demeure la conclusion de compilation : les validations sont détaillées par essai/configuration, sans remplacer une mesure sur un autre GPU. Une erreur du worker, un délai ou un reçu incohérent garde un enregistrement d’erreur.

Le schéma du reçu natif est [unreal-validation-v1.schema.json](../cyshaderforge/schemas/unreal-validation-v1.schema.json). Il contient l’identité exacte source/artefact/contexte/build moteur, le hash du plugin, GPU/vendor/device/pilote, RHI, conditions, cas, dispatchs, écarts et fichiers de readback. Python vérifie les empreintes et **recalcule les résultats depuis les octets** ; il ne se contente pas d’un booléen du plugin. L’export de l’expérience emporte ces fichiers et contrôle leur intégrité à la relecture.

Ce workload ne mesure aucun temps GPU et ne démontre pas l’équivalence d’une scène. Le package d’override reste `validation_only` (sans preuve jointe), ce qui ne l’empêche pas d’être installé et cooké pour tester.

## 2. Inventaire et lots reprenables

`unreal_jobs` lit l’index créé par `unreal-capture material` ou le démonstrateur matériau. Il décrit les jobs **effectivement observés**, plutôt que d’inventer toutes les combinaisons possibles du catalogue. Chaque job possède type/famille, étape, entrée, format, vertex factory, permutation et un ID stable calculé à partir de ces métadonnées et des octets du dump. Les commandes présentes dans les commentaires restent des données et ne sont jamais exécutées.

```powershell
& $cli unreal-jobs data/ue-material/material-capture.json --family material --stage pixel
& $cli unreal-jobs data/ue-material/material-capture.json --shader-type TBasePassVSFNoLightMapPolicy --vertex-factory FLocalVertexFactory --permutation 0
# Copier les ID renvoyés :
& $cli unreal-batch-create data/ue-material/material-capture.json ID_JOB_1 ID_JOB_2 --destination data/ue-batch
& $cli unreal-batch-run data/ue-batch --engine $ue --host-project $hostProject --max-jobs 1
& $cli unreal-batch-inspect data/ue-batch
& $cli unreal-batch-run data/ue-batch --engine $ue --host-project $hostProject
& $cli unreal-batch-export data/ue-batch data/ue-batch-export
```

L’inventaire accepte `query`, `family`, `stage`, `shader_type`, `vertex_factory`, `permutation`, `limit`, `offset` ; les réponses indiquent `total`, `next_offset`, et les erreurs d’entrées illisibles. Les chemins sont confinés. Les limites sont 4096 dumps dans l’index, 64 MiB par dump, 1 GiB total, 500 lignes par page et 64 jobs sélectionnés par lot.

La création copie les dumps sélectionnés et l’index dans le lot. La compilation ne dépend ensuite plus du dossier d’origine. Pour chaque job, le worker reconstruit le contexte natif avec le plugin, vérifie la sélection, crée une expérience individuelle et compile son original. Il n’ajoute pas une fausse variante pour obtenir cette compilation. Un job conserve les états `pending`, `running`, `compiled`, `rejected_compile`, `error` et toutes ses tentatives dans des répertoires distincts.

Le manifeste est sauvé avant et après chaque tentative. Une nouvelle exécution saute les jobs terminés ; `--retry-errors` reprend les erreurs techniques en conservant leurs anciennes traces. Une interruption brutale laisse une tentative reconnue comme interrompue à la reprise. Modifier un dump en place est refusé : créer un nouveau lot après une nouvelle capture. Un échec de compilation constitue un résultat terminal, distinct d’une erreur technique.

Le format public est [unreal-batch-v1.schema.json](../cyshaderforge/schemas/unreal-batch-v1.schema.json) :

```text
batch.json                       manifeste v1, jobs et journal des tentatives
index.json                       index source et son SHA-256
jobs/<id>/input.usf               snapshot immuable
jobs/<id>/attempt-<id>/capture/   contexte natif reconstruit
jobs/<id>/attempt-<id>/experiment/ historique, sources, diagnostics, compilation
```

Un verrou CyToolsCore interdit deux écrivains simultanés sur le même lot. L’export prend une sauvegarde SQLite cohérente des expériences et produit `checksums.json`. Les chemins des expériences se rebasent à la relecture. Copier un paquet exporté dans un nouveau dossier de travail avant de reprendre permet de préserver les checksums du paquet d’origine.

Un lot créé dans une session MCP temporaire doit être exporté avant `cy_finish_task`. Le parcours réel export → nettoyage → reprise est qualifié. `finished` indique que tous les jobs possèdent une conclusion de compilation ; il n’indique pas que leurs sorties ou leur performance ont été validées.

## 3. CyUI, agents et mémoire

L’onglet **Unreal** permet de choisir RHI/adaptateur, compiler une proposition, lancer son workload s’il existe et examiner son verdict. L’onglet **Lots Unreal** inventorie les jobs, permet d’en sélectionner plusieurs, suit les tentatives, reprend les jobs restants et exporte les preuves. Cliquer un job traité charge son expérience dans l’onglet Unreal.

Les opérations MCP sont `op_unreal_workloads`, `op_unreal_validate`, `op_unreal_jobs`, `op_unreal_batch_create`, `op_unreal_batch_run`, `op_unreal_batch_inspect`, `op_unreal_batch_export`, avec le même objet `parameters` et les mêmes jobs/annulations que le SDK. Elles n’imposent aucun fournisseur LLM. `unreal_prepare` ajoute les verdicts de workloads et les cas rejetés au retour d’expérience fourni aux agents.

La mémoire conserve les étapes de compilation antérieures et ajoute une preuve lorsque la validation hôte devient disponible. Une même tentative de validation réimportée est dédupliquée. `validated_only` signifie sorties correctes sur les cas listés, **sans crédit de gain**. `rejected_host_validation` conserve l’échec et le pénalise. La recherche peut proposer un précédent `historical_unreal_host_context`, clairement étiqueté, à un nouveau contexte Unreal qui n’a pas encore de GPU mesuré. Elle ne mélange pas les succès autonomes et les tests hôte.

Le JSONL inclut ces étiquettes et les reçus. Les transformer en positifs de performance serait incorrect. Aucun entraînement de modèle n’est effectué.

## Reproduction et couverture

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_host.py --destination data/reports/ue-host-new --backend d3d12
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_host.py --destination data/reports/ue-vulkan-new --backend vulkan --worker-timeout 1800
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_host.py --destination data/reports/ue-vulkan-sm5-new --backend vulkan --feature-level sm5 --worker-timeout 1800
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_batch.py --destination data/reports/ue-batch-new
```

Les scripts exigent de nouveaux dossiers. Les tests de lots réemploient l’index de capture conservé sous `data/reports/unreal55/postprocess-capture/` et le même build moteur. Voir [la qualification 0.11](../../data/reports/unreal011/VALIDATION.md) pour les parcours effectivement exécutés et leurs limites. Les scènes générales, la validation de variantes Material/Mesh Material, le moteur patché et le cook réel restent à réaliser.
