---
id: unreal-android
title: Valider les shaders Unreal cuits sur Android
description: Choisir un workload APK, déclarer ses entrées et conserver les lectures natives sur Quest.
section: Android et Quest
parent: quest
order: 41
sourceRevision: 1
previous: quest
next: campaigns
---

## Préparer un APK de qualification {#apk}

Utilisez le harnais privé Unreal Android/OpenXR fourni avec le moteur et les outils Android correspondants. `unreal_android_package`, `unreal_android_run`, `unreal_android_validate` et `unreal_android_scene_validate` sont exposés par CLI/SDK/MCP et **Quest / XR**. Consultez les arguments exacts avec `describe-operation`. Ces APK de développement sont des workloads de qualification, pas des remplacements généraux de jeux installés.

Identités de compilation natives, hashes source/artefact, identité APK, GPU/pilote/firmware Android et sorties brutes accompagnent chaque bilan. Compiler un format cible sous Windows est distinct de son exécution sur l’appareil. Les essais OpenXR demandent une vraie session stéréo active et le focus VR ; demander XR ne suffit pas.

## Essais de scènes Material cuites {#material}

Sélectionnez un candidat mobile vertex/pixel compilé, une sonde compilée distincte, un APK, une carte et le chemin objet exact du Material. Avec le hook runtime facultatif de bibliothèque cooked, le **même APK** lance les processus original, candidat, sonde visible et original restauré. Les images de référence sont répétées. Le reçu relie le shader natif demandé à son identité résidente ; ce sont les conventions d’identité Unreal, pas une attestation indépendante du bytecode GPU.

Références stables et sondes visibles sont obligatoires. `passed`, `rejected_outputs`, `inconclusive` et tentatives techniques `error` restent dans `android_scene_validations`. Le résultat garde `benchmarked: false`, n’accorde aucun gain mesuré et n’autorise pas le cook de production.

## Plans de caméras et de rendu {#scene-plan}

`scene_plan` suit AndroidScenePlan v1 : 1 à 16 cas nommés avec position, rotation, FOV et dimensions explicites. Le CLI charge le plan par `--scene-plan` ; SDK/MCP fournit l’objet. Le hash transféré et l’acquittement natif sont vérifiés. Un ancien APK ignorant le plan ne peut pas valider le scénario. Les configurations APK/carte/matériau/plan/matériel différentes restent séparées en mémoire.

## HDR mobile et post-process {#hdr}

Déclarez ensemble `mobile_hdr`, `post_processing` et `tone_mapper` dans `scene_plan.rendering`. HDR est une exigence de cook ; les autres champs choisissent les flags SceneCapture. Les captures post-process demandent un plan HDR explicite avant de démarrer le worker.

`backbuffer_dither_bits` va de 0 à 32. Zéro laisse Unreal choisir l’amplitude d’après le format ; une valeur positive demande `1 / (2^bits - 1)`. Elle change l’amplitude, pas le format BGRA8. Le reçu conserve configuration effective, état de vue persistant et flags de capture. Les profils sans tonemapper, avec tonemapper et amplitude explicite, et avec dither automatique ont des preuves distinctes.

## Indices temporels déclarés {#temporal}

Un cas peut déclarer `temporal_frame_index` dans [0,65535]. Le reçu natif doit acquitter `temporal_replay` avec les indices demandés et `view_setups: 10`. Un échauffement non mesuré sur tout le plan précède les références. Cela contrôle les deux indices publics de séquence de la capture possédée ; cela ne fige pas la simulation du monde et ne lit pas indépendamment les uniformes sur GPU. Les essais Quest nommés couvrent les indices 0 et 3 sur quatre vues, pas tout comportement temporel/XR.

## Buffers compute déclarés {#buffers}

`CyShaderForge.UnrealBufferComputePlan` v1 décrit 1 à 16 entrées/scalaires uint32 littérales pour `FCysfBufferProbeCS`. `unreal_android_buffer_validate` exécute original/candidat/restauré dans un APK avec hook et vérifie sorties exactes et 64 gardes. Les deux références doivent passer ; sinon le résultat est indéterminé. L’historique utilise `android_buffer_validations`.

## Textures compute déclarées {#textures}

`CyShaderForge.UnrealTextureComputePlan` v1 décrit des chaînes complètes de mips Texture2D R32_UINT littérales, dimensions, mip sélectionné et cas scalaires pour `FCysfTextureProbeCS`. `unreal_android_texture_validate` utilise des groupes fixes 8×8 et des sorties uint32 gardées, y compris les groupes partiels. Il garde `android_texture_validations`, son oracle et son identité de configuration propres. Un plan buffer ne peut pas remplacer un plan texture.

Les deux adaptateurs compute conservent plan d’entrée exact, identités compilées/natives et buffers bruts. La réussite valide ces seuls cas ; aucun n’ajoute d’ABI arbitraire ni de benchmark. Utilisez les [campagnes](doc:campaigns#android) pour préparer et reprendre des lignes mixtes sans recompiler.
