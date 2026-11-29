---
id: unreal
title: Démarrer une expérience de shader Unreal
description: Capturer un contexte compilateur natif, choisir un vrai job et valider par le parcours hôte adapté.
section: Unreal Engine
order: 30
sourceRevision: 1
previous: assistant
next: unreal-scenes
---

Le plugin et la passerelle facultatifs gardent les types moteur hors du cœur autonome. Une capture compilateur préserve famille, étape, permutation, vertex factory, pipeline et identité exacte du build moteur/compilateur. Elle ne constitue pas automatiquement un replay GPU portable.

## Préparer l’hôte et capturer {#capture}

Utilisez votre installation Unreal sous licence et l’hôte fourni ou une copie privée du projet. Compilez le plugin avec le moteur correspondant :

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$py = './runtime/python/Scripts/python.exe'
$ue = 'C:/UnrealEngine/UE_5.5'
$hostProject = (Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
& $py app/cysf.py unreal-capture catalog --engine $ue --host-project $hostProject --destination data/ue-catalog
& $py app/cysf.py unreal-capture global --shader-type FCysfSmokeCS --engine $ue --host-project $hostProject --destination data/ue-job
& $py app/cysf.py unreal-import data/ue-job --destination data/ue-experiment
& $py app/cysf.py unreal-prepare data/ue-experiment --strategy redundant_math
```

**Résultat attendu :** une capture native et une expérience avec son contexte exact. Soumettez le HLSL prétraité complet avec `unreal-propose ... --engine ... --host-project ...` ; inspectez avec `unreal-inspect` et exportez avec `unreal-export`. La compilation native seule n’établit pas la conformité des sorties.

## Choisir explicitement la cible {#targets}

La capture Global à cible explicite utilise un RHI nul et un format déclaré, indépendamment du GPU de l’éditeur. Les valeurs par défaut sont `PCD3D_SM6` ou Vulkan SM5/SM6 ; `--shader-format` prend la priorité, y compris pour Android. Vérifiez l’applicabilité de la permutation et les modules compilateurs disponibles. Un format listé ne prouve pas que le GPU ou SDK puisse l’exécuter.

Compilation/chargement du plugin et capture/compilation Global ont été exercés sous UE 5.5, 5.6, 5.7 et 5.8. Les qualifications scènes/cook restent attachées aux versions moteur nommées. Recapturez après changement d’identité de build.

## Choisir un workload adapté {#workloads}

Utilisez `unreal_workloads` pour découvrir les adaptateurs de validation. Les jeux compute/raster/Material contrôlés exercent des ABI déclarées. La [validation en scènes](doc:unreal-scenes) vérifie des shaders résidents sélectionnés ; [Slate UI](doc:unreal-ui) a son propre profil. Lots de compilation natifs et suites de scènes conservent des sélections explicites de jobs/variantes ; ils ne déduisent pas la couverture de scène d’un catalogue.

## Examiner les assets Material {#assets}

L’inventaire décrit cartes, matériaux des composants Mesh et blendables de post-process. Sélectionnez un vrai job natif avec type/étape/permutation/vertex factory. La présence dans l’inventaire ne prouve pas une contribution à l’image. L’évaluation du Material généré peut commencer par un [replay différentiel](doc:unreal-materials#differential), puis demande une validation hôte native. L’application durable suit le parcours distinct de [cook avec moteur source](doc:unreal-cook).
