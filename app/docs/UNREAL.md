# Passerelle Unreal — 0.19


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal/capture) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal/capture)

L’extension 0.19 ajoute les [scènes du renderer et les shader maps résidentes](UNREAL_SCENES.md), avec cartes et dépendances conservées, sondes de couverture, états non concluants, configuration de l’hôte, menu d’éditeur CyUI et paquets d’override traçables. Les limites et qualifications des différents parcours restent explicites.

Les [overrides durables, le cook audité et le contrôle du jeu cuit](UNREAL_COOK.md) complètent ce parcours. Le [rapport actuel](../../data/reports/unreal019/VALIDATION.md) distingue les étapes qualifiées et celles qui nécessitent un contexte moteur, une plateforme ou un scénario supplémentaire.

La [procédure de build et de démonstration depuis les sources](UNREAL_SOURCE_BUILD.md) reproduit le parcours Global jusqu’au jeu packagé et le parcours Material/Mesh Material jusqu’au cook.

Pour préparer un hôte isolé par version et éviter de partager des fichiers UHT/DLL entre moteurs :

```powershell
./runtime/python/Scripts/python.exe integrations/unreal/prepare_host.py --engine C:/UnrealEngine/UE_5.8 --destination data/my-host-ue58
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.8 -HostProject data/my-host-ue58/ShaderForgeHost.uproject
```

`--harness` active le module Runtime de contrôle. `--minimal` désactive les plugins moteur activés par défaut ; activer ensuite explicitement ceux requis par les assets du projet. Les sources et métadonnées générées restent dans cet hôte privé. La préparation refuse d’écraser un dossier existant.

L’extension 0.18 ajoute les [Texture2DArray et leur sélection de couche](UNREAL_MATERIAL_ARRAYS.md), avec description des couches, snapshots et conservation dans les lots et la mémoire des transformations.

L’extension 0.17 ajoute le [profil trilinéaire à LOD fractionnaires](UNREAL_MATERIAL_TRILINEAR.md), avec mélange entre mips, validation indépendante et conservation des cas dans les lots et la mémoire des transformations.

L’extension 0.16 ajoute un [profil bilinéaire avec mips explicites](UNREAL_MATERIAL_MIPS.md), un plan de stockage des mips et des LOD conservés par cas. Les profils point et bilinéaire possèdent des identités distinctes pour préserver les expériences antérieures.

L’extension 0.15 ajoute les [textures du Material contrôlé et leurs dépendances](UNREAL_MATERIAL_TEXTURES.md), conservées après export et reprise de lots. L’intégration échange des chemins, formats et empreintes dans JSON ; les types Unreal restent dans le plugin.

L’extension 0.14 ajoute des [entrées Material configurables](UNREAL_MATERIAL_INPUTS.md) et leur conservation dans les captures, lots, exports et exemples de la mémoire des transformations. Le cœur conserve ce contrat JSON sans dépendre des types Unreal.

L’extension 0.13 ajoute la [validation raster et le premier Material contrôlé](UNREAL_RASTER.md). Elle ne valide pas automatiquement les autres passes Material/Mesh ou une scène complète.

L’extension 0.12 ajoute les [sélections par format sans RHI et les lots de captures natives](UNREAL_TARGETS.md). La capture Global Shader ciblée est désormais indépendante du GPU ; l’exécution reste un parcours distinct.

L’extension 0.11 ajoute les [workloads contrôlés, inventaires et lots reprenables](UNREAL_WORKLOADS.md). La documentation ci-dessous conserve le contrat de capture/compilation 0.9 ; la validation d’artefacts 0.11 exige leur recompilation au format de replay identifié.

La priorité de cette version est la prise en charge des shaders Unreal, sans recherche de gains. Le plugin source est dans `integrations/unreal/CyShaderForge`. La première cible compilée et exécutée est **UE 5.5.4, build 40574608, Windows x64**. Des adaptateurs de patch existent pour 5.6 à 5.8 ; leur compilation et exécution restent à qualifier.

## Famille et étape

Global Shader, Material Shader et Mesh Material Shader sont des familles Unreal. Compute, vertex, pixel, mesh, ray tracing et work graphs sont des étapes/pipelines GPU. Un matériau produit plusieurs shaders, permutations, vertex factories et passes. La capture conserve ces dimensions.

Le catalogue parcourt les types, pipelines et vertex factories réellement enregistrés dans le projet chargé, y compris ses plugins actifs. Global, Material, Mesh Material, Niagara, OpenColorIO et Compute Kernel sont identifiés ; les autres types/fréquences sont conservés sans liste fermée. Le catalogue ne prouve pas que toutes les permutations sont applicables au RHI choisi.

Une capture suit la route `unreal_host` et utilise **la chaîne de compilation Unreal**. Elle n’est pas automatiquement un projet de replay autonome : les ressources GPU, l’état du renderer, la scène et les entrées doivent aussi être fournis pour exécuter un shader arbitraire. Les backends autonomes restent disponibles pour les projets v2 qui décrivent ce contexte.

## Installation

```powershell
.\integrations\unreal\build.ps1 -Engine C:\UnrealEngine\UE_5.5
```

L’hôte isolé est `integrations/unreal/Host/ShaderForgeHost.uproject`, associé à 5.5. Le module Editor du plugin se charge en `PostConfigInit`. Le cœur Python ne dépend d’aucun type Unreal. L’interface est l’onglet **Unreal de CyUI** ; le plugin n’ajoute pas d’interface Slate.

Pour un vrai projet, copier le dossier du plugin dans `Plugins/CyShaderForge`, l’activer et reconstruire avec le même moteur que le projet. Utiliser ensuite son `.uproject`. Les DLL de l’hôte ne sont pas universelles entre versions moteur.

## CLI, MCP et SDK

Les opérations `unreal_capture`, `unreal_import`, `unreal_prepare`, `unreal_propose`, `unreal_inspect`, `unreal_export` et `unreal_stage` sont accessibles dans CyToolsCore. MCP utilise `op_unreal_*` avec un objet `parameters`. L’installation moteur se transmet sous **engine_root**, le projet sous **host_project**. Aucun fournisseur LLM intégré n’est requis.

Choisir de nouveaux dossiers à chaque capture/export :

```powershell
$ue='C:\UnrealEngine\UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
$cli='.\runtime\python\Scripts\cysf.exe'
& $cli unreal-capture catalog --engine $ue --host-project $hostProject --destination data/ue-catalog
& $cli unreal-capture global --engine $ue --host-project $hostProject `
  --shader-type FCysfSmokeCS --permutation 0 --destination data/ue-global
& $cli unreal-capture material --engine $ue --host-project $hostProject `
  --material /Game/CysfDemo/M_Controlled --destination data/ue-material
```

Le matériau doit exister. `unreal-capture material_demo` crée et vérifie celui de l’hôte fourni ; `global_demo` exécute cinq tailles du Global Shader contrôlé. Ces actions utilisent un RHI matériel, `--backend d3d12` ou `vulkan` et `--adapter`. La qualification initiale Unreal porte sur DX12/NVIDIA. La qualification autonome Vulkan antérieure ne qualifie pas le plugin Unreal/Vulkan.

Sur un moteur stock, l’export matériau demande une recompilation en mémoire, attend la compilation asynchrone des assets et collecte les dumps frais. Il ne sauvegarde pas le matériau utilisateur. Le démonstrateur crée son propre asset dans `Content/CysfDemo`. Sélectionner ensuite un job de l’index :

```powershell
& $cli unreal-capture debug_dump --engine $ue --host-project $hostProject `
  --source data/ue-material/material-capture.json `
  --shader-type TBasePassPSFNoLightMapPolicy --vertex-factory FLocalVertexFactory `
  --permutation 0 --destination data/ue-material-job
& $cli unreal-import data/ue-material-job --destination data/ue-experiment
& $cli unreal-prepare data/ue-experiment --strategy redundant_math
# L’agent fournit un HLSL prétraité complet :
& $cli unreal-propose data/ue-experiment candidate.hlsl --engine $ue --host-project $hostProject
& $cli unreal-inspect data/ue-experiment
& $cli unreal-export data/ue-experiment data/ue-export
```

`unreal-propose --parent ID` crée une branche depuis une étape compilée. Le premier appel compile aussi la référence avec le même contexte. Les statuts sont `captured`, `compiled`, `rejected_compile`, `rejected_abi` et `rejected_error`. **compiled ne signifie pas équivalence des sorties** : seuls le compilateur et les bindings ont passé les contrôles. Les approximations, changements de précision et races exigent des tests hôte. Aucun classement de gains n’est produit ici.

`cyshaderforge.unreal.describe_debug_dump` lit les commentaires officiels comme métadonnées ; leur texte de commande n’est jamais exécuté. Les sélections ambiguës sont refusées. Exporter avant `cy_finish_task`. L’export contient un `experiment/` reprenable, contexte natif, snapshots, patches, diagnostics et artefacts. Le copier dans un nouveau dossier de travail avant de prolonger une branche préserve les checksums du paquet initial.

## Format de capture v1

Le schéma est `app/cyshaderforge/schemas/unreal-capture-v1.schema.json`.

| Élément | Contenu |
|---|---|
| `capture.json` | Version moteur exacte, sélection, provenance, codec, identité de contexte, SHA-256 des fichiers |
| `source.hlsl` | Source prétraitée modifiable du job |
| `job.bin` | `FShaderCompileJob::SerializeWorkerInput`, environnement partagé matérialisé et sorties du prétraitement |
| `secondary.hlsl` | Source secondaire si le format exige une compilation double ; son contexte natif est conservé |
| `defines.txt` | Définitions lisibles |
| `generated-includes.json` | Includes générés disponibles dans l’environnement capturé |
| `selection` | Famille/type, étape, entrée, format, permutation, vertex factory, source virtuelle, groupe de debug |

Le HLSL développé et le contexte conservent les dépendances du compilateur ; ils n’exportent pas tout le renderer ni les données GPU de la scène. Le codec est opaque pour Python et impose **le même build moteur** à la relecture. `shader.uebin` est un conteneur Unreal, pas un DXIL/SPIR-V à injecter directement dans un jeu.

Les dumps stock portent `capture_origin=unreal_debug_dump` et `identity_origin=caller_declared_debug_dump`. Leur sélection est rapprochée du catalogue, mais le contexte de debug reconstruit ne constitue pas une identité automatique de job pour le cook. `CaptureJob` et le hook conservent le job natif.

Les archives, sources et binaires sont vérifiés par empreintes. Les compilations utilisent un processus Unreal dédié, un worker CyToolsCore, un délai et l’annulation des descendants possédés. Unreal ouvre ses journaux via `-abslog` pour empêcher un service auxiliaire de garder un handle hérité sur un fichier temporaire.

## Overrides durables et cook

Le moteur stock ne fournit pas le point de substitution générique utilisé ici. Le générateur produit un patch RenderCore révisable **sans modifier l’installation** :

```powershell
.\runtime\python\Scripts\python.exe integrations/unreal/generate_engine_patch.py `
  --engine C:/UnrealEngine/UE_5.5 --destination data/ue55-engine.patch
```

Le patch ajoute un événement après prétraitement, avant stripping/hash, et une contribution à la clé de shader map. Le plugin peut capturer les jobs de toutes les familles passant par cette chaîne et substituer leur HLSL pendant une compilation Editor/cook. Les workers reçoivent ensuite la source par le protocole Unreal normal. Un job entièrement satisfait par le cache ne sera pas capturé sans nouvelle compilation.

L’activation exige un moteur recompilé depuis les sources et une reconstruction du plugin. Le moteur local est un **Installed Build** : son RenderCore n’a pas été modifié. Les adaptateurs 5.5/5.6 et 5.7/5.8 ont des points d’insertion distincts. Un dry-run du patch n’est pas un cook réellement exécuté.

Avec le moteur patché, `-CysfCaptureDir=<dossier absolu>` et `-CysfShaderFilter=<fragment de nom/type/source>` activent la capture des jobs correspondants. Le filtre doit être non vide. Chaque sous-dossier est identifié par son contexte. Ces arguments s’utilisent sur une compilation Editor ou un cook de qualification explicitement lancé dans l’hôte.

```powershell
& $cli unreal-stage data/ue-experiment ID_VARIANTE data/ue-override-preview
```

Cette commande prépare `overrides.json`, la source finale et un reçu de provenance, destinés à `Config/CyShaderForge/`. Elle ne les installe pas automatiquement et refuse une identité reconstruite depuis un dump de debug.

Chaque override contient contexte exact, version moteur, hashes de base/candidat, chemin relatif, variante et état. Les nouvelles captures utilisent `cysf-ue-input-v2` : une liste explicite de champs de compilation couvre moteur, type/VF/permutation, cible et format, entrée, chemin virtuel de source, paramètres de pipeline, environnement backend fusionné, disposition des paramètres racines et source prétraitée. Les noms du shader pour les diagnostics, le groupe de debug et les chemins de dumps ne participent pas à cette identité. Un format compilateur absent produit un refus explicite, sans déréférencement nul. Un contexte différent conserve l’original ; une base différente sur un contexte correspondant est une erreur. Le hash du manifeste contribue à la clé de shader map.

Les anciennes captures `cysf-ue-input-v1` restent lisibles et exportables pour examiner les expériences conservées. Leurs identifiants ne sont pas ceux du plugin v2 : recapturer les jobs et régénérer leurs overrides avant un nouveau cook avec ce plugin. Aucun ancien identifiant n’est converti ou deviné automatiquement. La stabilité au renommage concerne les seuls diagnostics : une modification réelle de la source générée ou de l’environnement change toujours l’identité.

L’état généré est `validation_only` : il peut être installé et cooké directement pour tester. `host_validated` est réservé aux variantes réellement vérifiées dans l’hôte ; la compilation seule ne le produit jamais. Les sources d’override restent persistantes, traçables et versionnables, y compris pour le HLSL généré d’un matériau, sans imposer une modification du graphe.

## Qualification et suite

Voir la [qualification UE 5.5](../../data/reports/unreal55/VALIDATION.md). Le catalogue et le codec représentent les familles enregistrées ; les tests ne démontrent pas chaque combinaison de matériau/VF/permutation. Les types Niagara/OCIO/Compute Kernel/Work Graph exigent les plugins et capacités du projet. Leur présence au catalogue ne valide pas leurs sorties.

Restent à qualifier : moteur patché et cook réel, scénarios de scènes générales, UE 5.6–5.8, Unreal/Vulkan et Android/Quest. Les gains seront recherchés après cette couverture fonctionnelle et la validation des workloads du projet.

Références : [développement de shaders Unreal](https://dev.epicgames.com/documentation/en-us/unreal-engine/shader-development-in-unreal-engine), [debug de compilation](https://dev.epicgames.com/documentation/en-us/unreal-engine/debugging-the-shader-compile-process-in-unreal-engine), en-têtes et sources du build moteur local.
