# Unreal : scènes, shader maps et variantes — 0.19


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-scenes/validation) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-scenes/validation)

Le profil `ui_material` ajoute les matériaux d'interface Slate, avec dimensions et teintes explicites à la place des caméras. Voir [le parcours projet existant et UI](UNREAL_UI_MATERIALS.md).

Le parcours `unreal_scene_v1` exécute les variantes dans le renderer d’Unreal : carte enregistrée, composants, géométrie, Vertex Factories, paramètres Material, textures et ressources de scène. Il complète les oracles contrôlés des versions précédentes. Le cœur Python échange du JSON et des fichiers ; les types et bibliothèques Unreal restent dans le plugin.

## Ce que vérifie une expérience

Une sélection contient le type, la permutation, la Vertex Factory et, lorsqu’il existe, le pipeline de shaders. Le plugin résout sa référence dans la shader map utilisée par le render thread. Le shader original recompilé doit avoir **le même hash de code que le shader résident** : une simple ressemblance de nom ou de bindings ne suffit pas pour réutiliser ses paramètres.

La variante et la sonde doivent conserver les bindings de la référence. Les signatures d’entrée/sortie, les payloads et les dimensions de groupes doivent également être conservés ; le code CPU d’Unreal qui soumet le travail n’est pas réécrit.

Dans un worker dédié, le plugin crée une nouvelle ressource RHI pour le code sélectionné tout en conservant les indices et les métadonnées de paramètres. La shader map n’est ni sauvegardée ni écrite dans le DDC par cette substitution temporaire. Les commandes de maillage en cache sont désactivées pour ce parcours. Le moteur installé et ses DLL ne sont pas modifiés.

Pour chaque caméra, cinq phases conservent leurs lectures RGBA32F :

1. Original recompilé.
2. Répétition de l’original.
3. Variante choisie.
4. Sonde volontairement différente, compilée séparément.
5. Restauration du shader résident original.

Le cœur recalcule les écarts depuis les octets. La règle par canal est `abs(original - valeur) <= absolute + relative * abs(original)`. Les valeurs non finies échouent. Les empreintes et la création des ressources RHI de chaque phase sont vérifiées contre les hashes du compilateur.

La sonde doit modifier l’image de **chaque** caméra. Une caméra hors objet, un shader inutilisé ou une référence instable donnent `inconclusive`. Ils ne pénalisent pas la variante comme une erreur de calcul. Une variante ne devient `passed` que si la référence est stable, restaurée, que la sonde est observée et que la variante respecte les tolérances.

Cette preuve concerne les sorties des scènes et caméras listées. Elle ne démontre pas l’équivalence pour toutes les scènes, tous les états temporels ou les buffers qui ne contribuent pas aux sorties observées. Aucune mesure de gain n’est produite par ce parcours.

## Démonstrateurs et commandes

```powershell
$py='./runtime/python/Scripts/python.exe'
$engine='C:/UnrealEngine/UE_5.5'
$hostProject=(Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
./integrations/unreal/build.ps1 -Engine $engine

& $py app/cysf.py unreal-scene-fixture --kind surface --engine $engine --host-project $hostProject --destination data/my-surface-scene
& $py app/cysf.py unreal-scene-fixture --kind lit --engine $engine --host-project $hostProject --destination data/my-lit-scene
& $py app/cysf.py unreal-scene-fixture --kind post_process --engine $engine --host-project $hostProject --destination data/my-postprocess-scene
& $py app/cysf.py unreal-scene-inspect data/my-surface-scene/scene.json
& $py app/cysf.py unreal-jobs data/my-surface-scene/material-capture.json --stage pixel
```

Les démonstrateurs créent leurs assets manquants dans `/Game/CysfScene/` puis les réutilisent. Ils utilisent une sphère et un matériau standard : surface non éclairée avec Texture2D, surface éclairée avec lumière directionnelle, ou matériau de post-traitement lisant `PostProcessInput0`. Les matériaux dont la compilation échoue sont refusés ; le matériau de remplacement du moteur n’est pas accepté comme preuve.

Les types effectivement observés et leur applicabilité restent à consulter dans le catalogue et les reçus. Le catalogue contient aussi des shaders non utilisés dans une caméra donnée.

```powershell
& $py app/cysf.py unreal-capture debug_dump --source data/my-surface-scene/material-capture.json --shader-type TBasePassPSFNoLightMapPolicy --vertex-factory FLocalVertexFactory --permutation 0 --engine $engine --host-project $hostProject --destination data/my-capture
& $py app/cysf.py unreal-import data/my-capture --destination data/my-experiment
& $py app/cysf.py unreal-prepare data/my-experiment --scene data/my-surface-scene/scene.json
# L’agent prépare deux sources complètes : une proposition et une sonde différente.
& $py app/cysf.py unreal-propose data/my-experiment data/proposal.hlsl --engine $engine --host-project $hostProject
& $py app/cysf.py unreal-propose data/my-experiment data/probe.hlsl --engine $engine --host-project $hostProject
# Remplacer les identifiants ci-dessous par ceux retournés par les propositions.
& $py app/cysf.py unreal-scene-validate data/my-experiment --variant ID_PROPOSITION --probe-variant ID_SONDE --scene data/my-surface-scene/scene.json --engine $engine --host-project $hostProject --backend d3d12 --adapter 0
& $py app/cysf.py unreal-export data/my-experiment data/my-export
```

Le script `app/scripts/qualify_unreal_scene.py` reproduit les contrôles correct/incorrect et les caméras non couvertes. Les dossiers de sortie doivent être nouveaux. Les scripts n’entraînent aucun modèle et ne cherchent aucun gain.

## Carte existante et format d’intégration

`unreal-scene-capture` reçoit un plan JSON. Il charge la carte enregistrée dans un processus isolé, provoque une compilation du matériau en mémoire, puis conserve les jobs réellement observés et les dépendances de packages. Il ne sauvegarde pas les assets du projet cible.

```json
{
  "schemaVersion": 1,
  "map": "/Game/Maps/ShaderTest",
  "material": "/Game/Materials/M_Target",
  "warmup_frames": 4,
  "comparison": {"absolute": 0.0001, "relative": 0.0001},
  "rendering": {
    "capture_source": "scene_color_hdr",
    "nanite": false,
    "post_processing": false,
    "tone_mapper": false
  },
  "cases": [{
    "id": "front", "width": 640, "height": 360,
    "location": [180, 0, 0], "rotation": [0, 180, 0], "fov": 60
  }],
  "global_shaders": [{"shader_type": "FSceneCapturePS", "permutation_id": 0}]
}
```

```powershell
& $py app/cysf.py unreal-scene-capture data/scene-plan.json --engine $engine --host-project $hostProject --destination data/project-scene
& $py app/cysf.py unreal-scene-export data/project-scene/scene.json data/scene-package
```

`scene.json` ajoute au plan le build moteur exact, les packages et leurs SHA-256, les identités des shaders résidents et le contexte de l’hôte. Le [schéma public](../cyshaderforge/schemas/unreal-scene-v1.schema.json) définit les limites : 32 caméras, dimensions jusqu’à 2048², 16 millions de pixels par phase, 512 fichiers de dépendances et 1 GiB de packages. Les dépassements sont refusés ; aucune dépendance n’est tronquée silencieusement.

Les sources de capture possibles sont `scene_color_hdr`, `final_color_hdr`, `scene_depth`, `device_depth`, `normal`, `base_color`. Le post-traitement et Nanite sont explicites. TAA, flou de mouvement et adaptation d’exposition sont désactivés dans ce parcours ; le monde ne reçoit pas de tick de simulation. Une scène animée ou un système nécessitant une simulation doit disposer d’un scénario approprié et de sa propre qualification.

L’hôte conserve les hashes du descripteur de projet, des configurations du projet/moteur/plugins et des modules concernés. Le replay refuse les configurations ou modules modifiés. Les fichiers de configuration et leurs éventuels secrets ne sont pas copiés : seules leurs empreintes sont enregistrées. Les CVars de rendu effectivement utilisés sont conservés dans le reçu.

Les captures de compilateur ajoutent le format, sa version, les identifiants de flags, les sorties de pipeline utilisées et les empreintes des modules de compilation. `compile_ms` mesure l’appel au compilateur et exclut le démarrage de l’éditeur et l’exécution GPU. Le codec opaque et les identifiants numériques de flags exigent toujours le même build moteur.

## Mesure GPU optionnelle

Un champ `timing` dans `scene.json` ajoute une mesure après les cinq phases de correction (scènes monde uniquement, pas l'UI) :

```json
"timing": {"rounds": 4, "warmup": 8, "samples": 31, "min_gain": 0.03, "max_cv": 0.1, "stable_power_state": false}
```

Pour chaque vue déclarée, le plugin alterne l'ordre original/candidat à chaque tour, fait `warmup` captures non mesurées, puis `samples` captures mesurées chacune par des timestamps GPU RHI (`RQT_AbsoluteTime`, en microsecondes). Le reçu porte `benchmarked: true` et les échantillons bruts ; `unreal_scene.check` recalcule médianes, CV et ratios appariés avec les mêmes règles que les expériences autonomes (`validation.paired_result`) et n'utilise jamais un verdict fourni par le reçu. Le résultat est dans `assessment.benchmark`. La mémoire crédite alors `measured_gain`, `no_gain`, `unstable` ou `binary_identical` au lieu de `validated_only`, uniquement si la scène passe.

La durée mesurée est celle de **toute** la capture SceneCapture2D de la vue : le changement du shader y est dilué par les autres passes. Ce n'est ni une mesure du jeu complet ni du runtime packagé. `stable_power_state: true` passe `D3D12.StablePowerState=2` au moteur et n'est accepté qu'en D3D12 avec le mode développeur Windows activé : sans lui, D3D12 retire le périphérique.

Essai réel (UE 5.5.4, RTX 3090, D3D12, scène `surface` régénérée, 3 vues 64–96 px, 4 tours × 15 échantillons) : environ 450–540 µs par capture, CV de 0,1 à 0,5. Le verdict est donc `unstable` et aucun gain n'est revendiqué. Pour des mesures exploitables, utiliser des vues plus grandes, davantage d'échantillons et, si possible, l'état d'alimentation stable.

## CyUI, éditeur et MCP/SDK

L’onglet Unreal de CyUI permet de créer les scènes, capturer un plan de projet, choisir une variante et fournir sa sonde. Les résultats distinguent les images différentes, la stabilité et la couverture du shader. La préparation de transformation peut joindre `scene` pour fournir le contexte des caméras et ressources à l’agent.

Le plugin ajoute une entrée **Tools → CyShaderForge — Scene shaders** dans l’éditeur. Elle prépare le plan de la carte enregistrée, du matériau sélectionné et de la caméra du viewport, puis ouvre l’application CyUI. Pour une installation du plugin hors du dépôt, configurer dans `EditorPerProjectUserSettings.ini` :

```ini
[CyShaderForge]
ToolExecutable=D:/Tools/CyShaderForge/CyShaderForge.exe
```

Cette entrée ne sauvegarde pas la carte ni les modifications en cours. La capture séparée utilise les données déjà enregistrées sur disque. Le lancement du menu et son interaction doivent être distingués de la compilation du plugin et des tests du commandlet.

Les opérations CyToolsCore sont `unreal_scene_fixture`, `unreal_scene_capture`, `unreal_scene_inspect`, `unreal_scene_export`, `unreal_scene_validate`. MCP les expose sous `op_...`, avec l’objet `parameters` habituel. Le SDK emploie le même contrat ; aucun fournisseur LLM particulier n’est imposé.

Exporter la scène et l’expérience avant `cy_finish_task` dans une session temporaire. Chaque validation conserve une copie de sa scène et des trois entrées compilées. L’export vérifie les octets et peut être repris dans un autre dossier. Le projet hôte et ses assets actifs doivent correspondre aux empreintes ; copier un rapport ne remplace pas le contenu ni la configuration d’un autre projet Unreal.

La mémoire garde `validated_only`, `rejected_host_validation` ou `inconclusive` avec contexte matériel et configuration. Aucun de ces états n’est un positif de performance. Les exports d’expériences/scènes doivent accompagner le JSONL pour réutiliser les assets et images lors d’un entraînement ultérieur.

## Autres propriétaires de shader maps

Les résolveurs intégrés couvrent Global, Material et Mesh Material. Un plugin propriétaire d’une autre shader map peut enregistrer `FSceneShaderResolver` depuis [CyShaderForgeSceneProvider.h](../../integrations/unreal/CyShaderForge/Source/CyShaderForge/Public/CyShaderForgeSceneProvider.h). Le plan indique `shader_provider`, `provider_context`, `shader_selections` et les `additional_packages` nécessaires.

Le fournisseur doit maintenir sa shader map en vie et rendre sa référence du render thread disponible. Les mêmes contrôles de code résident, bindings, ressources RHI, référence et sonde s’appliquent. L’existence de cette interface ne constitue pas une qualification des simulations Niagara, OCIO ou Compute Framework : leurs ressources, leurs états et leurs sorties doivent être effectivement exercés.

Les captures natives conservent aussi le nom de pipeline lorsqu’il apparaît comme composant exact du groupe de compilation Unreal. Le contexte de compilation enregistre les SHA256 de `Build.version` et du module RenderCore chargé : les nouvelles captures sont refusées avant désérialisation si ces octets diffèrent, y compris entre moteurs source portant tous deux un changelist zéro. Les noms, permutations ou chemins seuls ne constituent pas une identité de build suffisante.

## Application durable et cook

Une capture de dump reconstruit reste refusée pour une substitution automatique de cook. Utiliser une capture de job exact provenant du hook moteur documenté dans [UNREAL.md](UNREAL.md).

`unreal-stage` produit par défaut un paquet `validation_only`. `--validation-id` peut joindre une validation de scène réellement passée de cette variante exacte et produire l’état `host_validated`, avec toutes ses preuves. Le paquet reste non installé et `cook_tested=false`.

`unreal-override-install` vérifie les preuves indépendamment et interroge le plugin de l’hôte : l’installation est refusée si les hooks RenderCore ne sont pas effectivement compilés. Sur un hôte approprié, il écrit uniquement la configuration du projet, conserve les packages immuables et crée une transaction avec sauvegarde. `unreal-override-rollback` refuse d’écraser des modifications ultérieures et conserve la provenance.

Un paquet préparé, un patch généré et un cook réussi sont trois résultats distincts. Les rapports de qualification précisent les étapes réellement effectuées, les moteurs/backends et le matériel utilisés.
