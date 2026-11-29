# Unreal 0.14 : matériaux à paramètres et entrées reproductibles


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/parameters) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/parameters)

L’extension [Material texturé 0.15](UNREAL_MATERIAL_TEXTURES.md) ajoute un workload distinct et des snapshots de dépendances. Le graphe et les entrées scalaires/vectorielles de cette page conservent leur contrat.

L’adaptateur `controlled_material_parameters_v1` exécute le **binaire candidat** de `FCysfMaterialPreviewPS` avec le matériau `/Game/CysfDemo/M_Parameterized`. Il utilise un vrai `FMaterialShader`, son contexte généré, les uniformes évalués par Unreal et une `UMaterialInstanceDynamic`. Il étend les [adaptateurs raster 0.13](UNREAL_RASTER.md) ; leurs identifiants restent inchangés.

Le graphe contrôlé possède trois paramètres : `CysfColor` (vecteur RGB), `CysfGain` (scalaire) et `CysfBias` (vecteur RGB). Son émissif est `max(0, Color * Gain + Bias)`. Le maximum correspond à **GetMaterialEmissive** pour cet asset standard, dont l’émissif négatif est désactivé. Les entrées négatives sont autorisées ; les sorties négatives sont ramenées à zéro par Unreal. Les sorties HDR supérieures à 1 sont conservées.

## Exécution et oracle

Pour chaque jeu d’entrées, le commandlet crée les valeurs de l’instance dynamique puis attend leur propagation au render thread. Il évalue le buffer Material depuis son render proxy, vérifie son layout et le lie au pixel shader créé depuis l’artefact candidat. Les expressions uniformes peuvent être calculées par les preshaders Unreal, comme lors du parcours normal. Le shader vertex compagnon reste capturé et compilé dans chaque preuve.

Chaque jeu est testé sur **1×1, 2×3, 7×5, 16×16 et 31×17**. Les cinq jeux prédéfinis couvrent valeurs par défaut, zéro, entrées négatives, HDR et combinaison de gain négatif/biais. Cela donne **25 images par validation**. L’alpha attendu vaut 1, la cible est RGBA16F et les fichiers lus sont RGBA32F little-endian. L’oracle CPU quantifie ses résultats au format half **vers zéro**, puis applique la tolérance absolue 0.0001. Les canaux non finis sont rejetés.

La conversion Direct3D d’un flottant vers une représentation flottante de précision inférieure utilise l’arrondi vers zéro. Ce comportement est distinct de l’arrondi au plus proche utilisé par défaut par les conversions half de Python et par `FFloat16`. Voir la [spécification Microsoft, conversion flottante §3.2.2](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#3.2.2). Le reçu le déclare par `oracle_quantization: d3d_float32_to_float16_rtz`. Le workload paramétré refuse actuellement le replay Vulkan, dont l’oracle de conversion doit être qualifié séparément.

Python vérifie tous les octets, les empreintes, le produit exact des identifiants d’entrées et des tailles, les paramètres annoncés pour chaque image, les écarts et le verdict. Un cas manquant, dupliqué, des paramètres différents ou des images répétant seulement les valeurs par défaut ne constituent pas une preuve valide. Référence et candidat doivent conserver le même matériel, pilote, plugin, pipeline compagnon et conditions déclarées.

Le contrôle incorrect applique `saturate` à la sortie du shader original. Il conserve le binding Material et compile. Il peut réussir les images aux paramètres par défaut tout en détruisant les valeurs HDR ; ces dernières entraînent son rejet. Il s’agit d’un contrôle de validation, sans affirmation de gain.

## Format d’entrées

Le [schéma public](../cyshaderforge/schemas/unreal-material-inputs-v1.schema.json) décrit `schemaVersion`, l’oracle `linear_emissive_v1` et 1 à 32 cas. Chaque cas contient `id`, `color[3]`, `gain` et `bias[3]`. Les identifiants sont uniques, commencent par une lettre minuscule et contiennent au plus 32 caractères parmi lettres minuscules, chiffres, `_` et `-`.

Les valeurs sont finies, comprises entre -16 et 16, par pas de **1/16**. Cette grille bornée permet de calculer exactement produits et sommes en float32 avant conversion RGBA16F. Elle est une limite explicite du premier adaptateur, pas un format universel de matériau. Un autre graphe ou d’autres règles numériques nécessitent un autre oracle et une qualification.

La capture conserve la suite sous `material_context.input_suite`, avec le chemin, le snapshot et le SHA-256 de l’asset, le hash du shader résident et les layouts d’uniformes. Le manifeste de capture est immuable dans l’expérience. Le lot compare aussi son contexte au snapshot de l’index initial, y compris les entrées, avant reprise. Les exports et les exemples JSONL de la mémoire conservent ce contexte. Le replay demande toujours le même asset actif dans le projet hôte ; l’export ne l’installe pas automatiquement.

Les reçus raster v1 acceptent jusqu’à 160 images pour ce workload. Chaque image ajoute `input_id` et `parameters`, qui doivent correspondre exactement à la capture. Les anciens workloads restent limités en pratique à leurs cinq tailles par la vérification indépendante. Les premières preuves 0.14 sans champ de quantification ne sont relisibles que si tous les résultats attendus sont représentables exactement en half ; les cas nécessitant un arrondi exigent le contrat explicite.

## Utilisation CLI

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$ue='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
$cli='./runtime/python/Scripts/cysf.exe'

# Sans --material-inputs-file : cinq jeux prédéfinis.
& $cli unreal-capture material_parameters_fixture --engine $ue --host-project $hostProject `
    --adapter 1 --destination data/parameter-fixture-new `
    --material-inputs-file examples/unreal/material-inputs.v1.json
& $cli unreal-capture debug_dump --engine $ue --host-project $hostProject `
    --source data/parameter-fixture-new/material-capture.json --shader-type FCysfMaterialPreviewPS `
    --destination data/parameter-capture-new
& $cli unreal-import data/parameter-capture-new --destination data/parameter-experiment-new
& $cli unreal-prepare data/parameter-experiment-new
```

`unreal-propose` compile ensuite la proposition et l’original si nécessaire. `unreal-validate --workload auto` choisit l’adaptateur selon le type **et l’asset**. `unreal-export` conserve l’expérience complète. Choisir de nouveaux répertoires pour chaque reproduction ; ne pas réécrire les preuves existantes.

## CyToolsCore et CyUI

L’opération MCP/SDK `unreal_capture` accepte `kind: material_parameters_fixture` et l’objet facultatif `material_inputs`. Les entrées sont vérifiées avant de lancer l’éditeur. Sans cet objet, le plugin fournit les cinq jeux prédéfinis. Les opérations `unreal_jobs`, `unreal_batch_create`, `unreal_batch_export` et `unreal_batch_run` conservent les paramètres et l’asset à travers nettoyage MCP, export et reprise. `unreal_prepare` présente les entrées et l’oracle à l’agent ; l’export JSONL de la mémoire les conserve également. Une validation seule n’augmente pas le score de gains mesurés.

Dans l’onglet **Unreal** de CyUI, le bouton « Préparer le matériau à paramètres scalaires et vectoriels » utilise les jeux prédéfinis ou le fichier JSON indiqué. Extraire ensuite le job `FCysfMaterialPreviewPS`, l’importer et proposer une variante. La vue d’expérience affiche la suite immuable et les résultats pour chaque couple entrée/taille.

Le filtre « Jeu de paramètres » permet de lire cinq images à la fois. Le verdict reste calculé sur tous les cas conservés : choisir les valeurs par défaut dans cette vue ne transforme pas une variante rejetée sur le HDR en variante acceptée.

## Reproduction et limites

```powershell
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py --kind material_parameters --adapter 0 --destination data/qualification-parameters-new
$env:CYSF_UNREAL_TEST='1'
runtime/python/Scripts/python.exe -m pytest app/tests/test_unreal014_mcp.py -q
```

La [qualification 0.14](../../data/reports/unreal014/VALIDATION.md) identifie les matériels, pilotes, binaires et parcours effectivement vérifiés. L’adaptateur reste limité à ce graphe unlit et à ses uniformes ; il ne couvre pas encore les textures, les autres passes Material/Mesh, une scène représentative, le remplacement durable au cook ni tous les shaders d’un projet. L’exécution Unreal/Vulkan, UE 5.6–5.8 et Quest restent à qualifier séparément. Aucun benchmark GPU ni gain de jeu n’est revendiqué ici.
