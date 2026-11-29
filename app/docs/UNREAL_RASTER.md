# Unreal 0.13 : validation raster et premier shader Material contrôlé


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/profiles) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/profiles)

L’extension [Material à paramètres 0.14](UNREAL_MATERIAL_INPUTS.md) ajoute un adaptateur distinct, plusieurs jeux de valeurs et des instances dynamiques. Les trois adaptateurs décrits ici conservent leurs identifiants et formats de preuve.

Cette version ajoute trois adaptateurs au workload compute 0.11. Ils exécutent **l’artefact de la variante sélectionnée**, avec un pipeline et des entrées définis, puis vérifient les pixels lus sur le GPU. La première cible reste UE **5.5.4-40574608**, Windows x64. Aucune mesure de performance n’est ajoutée.

| Workload | Type / famille / étape | Shader compagnon | Ressources |
|---|---|---|---|
| `controlled_vertex_v1` | `FCysfRasterVS` / Global / vertex | `FCysfRasterPS` fixe | aucun buffer de sommets ni ressource shader |
| `controlled_pixel_v1` | `FCysfRasterPS` / Global / pixel | `FCysfRasterVS` fixe | aucune ressource shader |
| `controlled_material_v1` | `FCysfMaterialPreviewPS` / Material / pixel | `FCysfRasterVS` fixe | buffer Material évalué par Unreal, samplers internes autorisés |

Ces types sont enregistrés par le plugin. Le pixel shader Material dérive de **FMaterialShader**, compile avec `/Engine/Generated/Material.ush` et évalue l’émissif du graphe du matériau. Le shader GPU est créé depuis le binaire candidat ; le shader résident d’Unreal sert à vérifier le contexte et à préparer les données du matériau. Son binaire ne remplace pas discrètement le candidat.

Ce premier adaptateur concerne le matériau unlit contrôlé `/Game/CysfDemo/M_Controlled`. Il ne valide pas automatiquement les shaders BasePass, les vertex factories, les matériaux texturés, les autres passes ou une scène complète. Le catalogue et la chaîne de compilation continuent à préserver ces autres contextes ; ils nécessitent leurs propres adaptateurs d’exécution.

## Pipeline et vérification indépendante

Chaque exécution dessine un triangle plein écran avec `SV_VertexID`, trois sommets, un seul échantillon, sans profondeur, culling ni blending. La cible est RGBA16F ; la lecture est convertie en **RGBA32F little-endian**, conservée dans des fichiers `.rgba32f`.

Les cinq tailles sont **1×1, 2×3, 7×5, 16×16 et 31×17**. Elles couvrent petites images, dimensions impaires et rapports d’aspect différents. Le résultat Global attendu, pour un pixel `(x,y)`, est `((x%8+1)/16, (y%8+1)/16, 0.75, 1)`. Le résultat Material attendu est `(0.25, 0.5, 0.75, 1)`. Tous les canaux doivent être finis ; la tolérance absolue est **0.0001**, sans tolérance relative. Une zone non couverte garde la couleur transparente initiale et échoue notamment sur l’alpha.

L’original est testé avant la variante. Python recharge les octets et recalcule les différences, le nombre de pixels rejetés, les valeurs non finies et l’erreur maximale. Il contrôle les tailles, identifiants et empreintes, ainsi que la cohérence du verdict. Une variante ne devient pas correcte par une simple compilation réussie ou un booléen du plugin.

Le shader compagnon est capturé et compilé dans chaque répertoire de validation. Son contexte, sa source, son reçu et son artefact sont conservés. Python vérifie sa sélection, son identité de compilation et tous ses fichiers, puis vérifie que le même artefact accompagne référence et candidat. Une incohérence d’environnement ou de compagnon devient une erreur, sans étiquette positive dans la mémoire.

## Matériau : asset et uniformes

`material_fixture` prépare le matériau contrôlé et attend explicitement `ForceRecompileForRendering(Synchronous)`. Attendre seulement les jobs déjà soumis ne suffit pas : un cache matériau peut encore préparer des soumissions. Cette action **capture et compile**, sans annoncer de validation d’image.

Son index contient `material_context` : chemin d’asset, fichier snapshot, SHA-256 de l’asset et hash de sortie du shader résident. L’extraction du job copie l’asset dans `material-assets/M_Controlled.uasset` et l’ajoute aux fichiers immuables de la capture. `uniform_buffer_layouts` consigne les hashes des layouts de buffers de l’environnement compilateur.

Le replay exige le même asset actif dans le projet hôte, vérifié par SHA-256. Il demande explicitement la permutation résidente, vérifie son hash, évalue ses uniformes avec le render proxy Unreal et compare leur layout au contexte capturé. Le candidat doit conserver exactement le binding Material attendu. Les ressources internes de type sampler sont autorisées ; les textures et autres ressources demandent un autre adaptateur. La copie exportée de l’asset constitue une preuve et une dépendance de reproduction ; elle n’est pas installée automatiquement dans un autre projet.

Le lot de compilation conserve aussi ce contexte et le snapshot d’asset lorsqu’il sélectionne `FCysfMaterialPreviewPS` depuis un index de fixture. Après export et nettoyage MCP, sa reprise reconstruit la capture complète, avec asset et layout. Un ancien dump isolé dépourvu de ces informations demeure compilable mais ne permet pas ce replay Material.

## Utilisation

L’ancienne action `material_demo` passe désormais par ce même replay d’artefacts, avec vérification indépendante en Python. Elle conserve un index de capture, cinq images et un reçu sous `preview/`. L’ancien aperçu Canvas dépendait de données de scène incomplètes dans le commandlet et n’est plus utilisé par cette action.

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$ue='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
$cli='./runtime/python/Scripts/cysf.exe'

# Global vertex ou pixel, sans RHI lors de cette capture :
& $cli unreal-capture global --shader-type FCysfRasterPS --engine $ue --host-project $hostProject --destination data/raster-capture

# Pour le Material contrôlé :
& $cli unreal-capture material_fixture --engine $ue --host-project $hostProject --destination data/material-fixture
& $cli unreal-capture debug_dump --source data/material-fixture/material-capture.json --shader-type FCysfMaterialPreviewPS --permutation 0 --engine $ue --host-project $hostProject --destination data/material-capture

# Importer l’une de ces captures, préparer une proposition HLSL complète :
& $cli unreal-import data/material-capture --destination data/material-experiment
& $cli unreal-prepare data/material-experiment
& $cli unreal-propose data/material-experiment candidate.hlsl --engine $ue --host-project $hostProject
& $cli unreal-validate data/material-experiment --variant ID_VARIANTE --workload auto --backend d3d12 --adapter 0 --engine $ue --host-project $hostProject
& $cli unreal-export data/material-experiment data/material-export
```

`auto` choisit l’adaptateur de la capture. Un nom explicite incompatible est refusé. Les formats desktop de replay sont `PCD3D_SM6`, `SF_VULKAN_SM5` et `SF_VULKAN_SM6` ; la qualification de compilation d’une cible Android ne permet pas de l’exécuter dans le RHI Windows. Les profils raster contrôlés décrits ici ne sont pas qualifiés sur le RHI Unreal/Vulkan. Le [profil UI Slate](UNREAL_UI_MATERIALS.md) possède ses propres preuves SM5/SM6 sur NVIDIA et AMD intégré.

## API, interface et mémoire

`unreal_workloads` décrit les quatre adaptateurs, leurs sélections et contraintes. Les reçus compute v1 restent lisibles ; les nouveaux reçus suivent [unreal-raster-validation-v1.schema.json](../cyshaderforge/schemas/unreal-raster-validation-v1.schema.json). `unreal_validate` utilise les mêmes opérations SDK / `op_unreal_validate` MCP et le même worker isolé, avec annulation et délai.

`unreal_prepare` inclut le workload, l’identité du matériau, les layouts et les retours des validations. L’orchestrateur reste indépendant des types Unreal. Ajouter un workload ne modifie pas les connecteurs IA.

CyUI expose la préparation de la fixture, la sélection du type, la compilation et la validation. Les résultats distinguent tailles d’images et groupes compute, montrent les premiers pixels différents et identifient le compagnon. Le verdict reste attaché à chaque essai et configuration matérielle ; il ne transforme pas une compilation en validation générale.

La mémoire distingue `compile_only`, `validated_only`, `rejected_host_validation` et `inconclusive`. Les positifs de correction restent sans crédit de gain. Les exports conservent sources, patchs, contexte, asset, compagnons, readbacks et rapports. Aucun entraînement n’est lancé et aucun override n’est autorisé pour le cook par ces validations.

## Reproduction et limites

```powershell
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster.py --kind material --adapter 0 --destination data/reports/material-new
runtime/python/Scripts/python.exe app/scripts/qualify_unreal_raster_matrix.py --destination data/reports/raster-matrix-new
$env:CYSF_UNREAL_TEST='1'
runtime/python/Scripts/python.exe -m pytest app/tests/test_unreal013_mcp.py -q
```

La matrice fournie attend NVIDIA à l’index 0 et AMD à l’index 1 et contrôle le vendor réellement observé. Utiliser le script individuel pour d’autres configurations. `--capture` permet de repartir d’une capture vérifiée dans une **nouvelle** expérience. Les contrôles négatifs modifient la couverture vertex ou ajoutent un décalage au rouge ; ils ne sont pas des propositions d’optimisation.

Voir [les preuves 0.13](../../data/reports/unreal013/VALIDATION.md) pour les configurations effectivement testées. Les autres shaders Material/Mesh, les ressources supplémentaires, les scènes représentatives, le moteur patché/cook réel, UE 5.6–5.8 et l’exécution Quest restent des étapes distinctes. Aucun gain dans un jeu n’est démontré par ces images isolées.
