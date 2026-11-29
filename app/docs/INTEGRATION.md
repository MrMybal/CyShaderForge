# Contrat d’intégration v1


[Current user manual · English](../../Documentation/Documentation.html#/en/integration/host) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/integration/host)

Le parcours Unreal actuel est décrit dans [UNREAL_SCENES.md](UNREAL_SCENES.md) et [UNREAL_COOK.md](UNREAL_COOK.md) : bundles de scènes, shader maps et pipelines, preuves de contribution, MCP/SDK, application durable dans la configuration du projet, audit du cook et contrôle facultatif du runtime. Le [rapport de qualification](../../data/reports/unreal019/VALIDATION.md) précise les versions et scénarios vérifiés. Les objectifs initiaux et qualifications historiques ci-dessous restent rattachés à leurs versions.

Le profil de scène `ui_material` décrit les matériaux UI Slate par dimensions, teinte RGBA et temps de jeu par cas. Le même historique et les mêmes opérations MCP/SDK conservent la validation et les lectures GPU. Les dépendances optionnelles absentes restent explicites. Voir [le contrat de replay UI et la copie privée d'un projet existant](UNREAL_UI_MATERIALS.md).

## Frontière du cœur

Un connecteur produit un dossier `project.cysf.json` conforme au schéma v1 ou [v2](PROJECT_FORMAT_V2.md), puis consomme un dossier d’export. Le format du reçu d’intégration reste v1. Aucune bibliothèque Unreal, aucun `FString`, `FShader`, objet UObject ou RHI ne traverse cette frontière. Le protocole Python [HostConnector](../cyshaderforge/integration.py) documente quatre opérations : exporter le contexte, prévisualiser les changements, appliquer une modification revue, valider dans l’hôte. Le [plugin et la passerelle Unreal](UNREAL.md) fournissent les captures et compilations natives. Le replay autonome et les captures de compilateur ont des contrats distincts. Le cook via hook moteur dispose désormais de preuves UE 5.5 source nommées pour Global compute et Mesh Material ; leur portée exacte et la distinction jeu packagé/recook figurent dans [UNREAL_COOK.md](UNREAL_COOK.md).

Le catalogue `operations.json` décrit les opérations et leurs schémas. Le terminal, les transports MCP du SDK et le chat intégré utilisent les mêmes handlers et identités applicatives. [Modes de connexion et comportement des jobs](CYMCP.md).

Le [runner Android/Quest](QUEST.md) conserve ces mêmes projets et reçus : `backend: vulkan` choisit l’API, et les paramètres d’opération `execution_target: android` et `android_device` choisissent le périphérique ADB. L’environnement sauvegardé distingue le GPU Android, son firmware, son pilote et le compilateur Windows. Le champ opaque `integration.targetPlatform` n’active aucune exécution distante à lui seul. Un connecteur Unreal Android doit encore fournir et qualifier son propre workload RHI/scène ; le runner compute autonome ne le remplace pas.

## Bundle entrant

Le connecteur matérialise les chemins virtuels des includes dans un arbre relatif portable. Il conserve les fichiers d’origine et un mapping dans `integration`. Exemple de convention pour le futur connecteur Unreal :

```json
{
  "producer": "unreal-global-compute-connector",
  "formatVersion": 1,
  "engineVersion": "version exacte à capturer",
  "engineRevision": "commit ou identifiant de build",
  "targetPlatform": "plateforme RHI cible",
  "shaderClass": "classe Global Shader contrôlée",
  "virtualSource": "/Project/Shaders/Example.usf",
  "permutation": {"id": "identifiant", "definitions": {}},
  "sourceMapping": [
    {"bundle": "shaders/Example.hlsl", "host": "Shaders/Example.usf", "sha256": "empreinte de la source avant modification"}
  ],
  "workloads": [{"id": "scene-test", "capture": "référence de capture", "parameters": {}}]
}
```

Ces métadonnées sont opaques et ne lancent aucune commande. Le projet contient séparément les définitions DXC, ressources, constantes, dispatchs/draws, étapes liées, fixtures et tolérances utilisables par le backend autonome. Le v2 permet textures, samplers et pipelines raster classiques ; un contexte RHI complexe exige néanmoins un export exact de ses ressources et états. Le connecteur doit fournir une représentation prise en charge ou refuser la capture, et conserver les états manquants comme non validés.

## Résultat et application durable

`integration-result.json` donne l’ID de variante, son parent, l’empreinte de l’original, l’empreinte proposée, la configuration matérielle, les chemins source/patch/rapport et le bloc `integration` reçu. Les sources, includes, tests et mesures brutes accompagnent le résultat ; `checksums.json` permet de vérifier le paquet.

Le connecteur vérifie que les sources hôte correspondent encore aux empreintes d’origine. En cas de divergence il présente un conflit, sans écraser les changements du développeur. Il présente le diff, conserve une sauvegarde ou un commit, applique la transformation aux **sources durables**, et enregistre un reçu reliant source, variante, permutation et révision hôte. Le remplacement d’un shader compilé en mémoire n’est pas une application durable.

Le patch exporté est relatif au parent. Pour une branche à plusieurs transformations, l’historique et ses snapshots permettent de calculer la différence entre la référence originale et la source sélectionnée. L’application hôte doit utiliser le bon hash de base et la source finale ; elle ne doit pas appliquer aveuglément le dernier patch au fichier original.

Pour les matériaux, l’extension RenderCore conserve un override durable du HLSL généré, appliqué à la compilation pendant le cook, sans modifier le graphe du matériau. Cet override est indexé par source/contexte/permutation exacts, invalidé après changement et réintégré par la chaîne Unreal ; substituer seulement un binaire compilé ne fournit pas ce mécanisme. Cette voie exige un moteur source recompilé. Les preuves de scène et de recook BasePass pixel restent distinctes de la validation d’un matériau arbitraire dans un jeu packagé ; voir [UNREAL_COOK.md](UNREAL_COOK.md).

## Validation Unreal en phase 2

Commencer par un Global Shader compute contrôlé : deux buffers simples, permutation connue, fixtures déterministes et instrumentation explicite. Recompiler avec la chaîne Unreal, vérifier les sorties dans le RHI concerné, puis mesurer le shader et le frame complet dans plusieurs scènes représentatives. Enregistrer version moteur, paramètres graphiques, résolution, scènes, GPU, pilote, RHI, permutations, températures/horloges connues et dispersion.

Les gains autonomes sont des candidats. Un cache différent, le scheduling des passes, les dépendances, l’occupation mémoire ou un autre goulot peuvent changer le résultat du jeu. Élargir ensuite aux autres compute shaders, aux textures et enfin aux matériaux selon ces validations. Les résultats hôte doivent être conservés à côté des résultats autonomes, avec une portée distincte.

## CyGPUInspector

Le projet [CyGPUInspector](https://github.com/MrMybal/CyGPUInspector) a été examiné pour cette livraison. Son exécutable local `CyGPUInspectorShaderTests.exe` a exécuté **183 contrôles sans échec** ; le journal livré est dans `data/reports/inspector-shader-tests.txt`. Aucun de ses composants n’est lié ou copié dans CyShaderForge.

Le parcours utile est une coopération entre deux serveurs MCP :

1. Dans CyGPUInspector, lire les dispatchs, ressources, shaders et mesures avec les outils de lecture ; produire un analysis snapshot.
2. Identifier un shader et ses dépendances avec leur provenance. Un HLSL décompilé est une reconstruction ; le marquer comme tel.
3. Construire explicitement les fixtures et le contexte de compilation du projet CyShaderForge, puis lancer `op_run`, `op_prepare` et `op_propose`.
4. Après revue de l’export, mesurer de nouveau dans l’application/scène via l’hôte et CyGPUInspector, avec les autorisations propres à ce dernier.

Les captures CyGPUInspector fournissent du contexte et des observations ; elles ne constituent pas un mécanisme général de replay. Les temps par commande, par passe et le temps du noyau isolé CyShaderForge n’ont pas la même portée. Aucun gain dans une scène n’est déclaré vérifié dans cette livraison. Un import automatique de capture et une intégration de profilage en jeu restent prévus.

## Vulkan et Quest

Le backend Vulkan est implémenté sous Windows x64 et respecte les mêmes sorties de compilation/exécution, avec SPIR-V, sélection explicite du device, requêtes timestamp Vulkan, validation/readback, isolation et identité pilote/device. Voir [VULKAN.md](VULKAN.md). Le format v2 décrit les textures, buffers, samplers, formats, tableaux de descripteurs et géométries de ray tracing inline de façon explicite. L’orchestrateur et le protocole agent sont communs aux deux backends. Un SPIR-V autonome n’est pas automatiquement compatible avec les conventions de binding et la compilation du RHI Unreal ; le futur connecteur devra réintégrer et valider avec la chaîne moteur exacte.

Pour Quest/Snapdragon, distinguer CPU ARM64 et GPU Adreno. Le [worker Android/Vulkan](QUEST.md) exécute désormais les workloads compatibles sur le casque via ADB. Le [harness Unreal Android/XR](UNREAL_ANDROID.md) ajoute `unreal_android_package`, `unreal_android_run`, `unreal_android_validate` et `unreal_android_scene_validate` à CyMCPSDK, à la CLI et à CyUI. Les reçus séparent GPU/pilote/firmware, identité de l’APK et de la compilation, sorties, conditions et timestamps. Une validation XR demande une session réellement active ; le temps ADB ne devient jamais un temps GPU.

`unreal_android_scene_validate` accepte une expérience Material/Mesh Material vertex ou pixel mobile, les variantes compilées `variant` et `probe_variant`, un `apk`, une `map` et le chemin objet exact `material`. Le [contrat détaillé](UNREAL_ANDROID_MATERIAL.md) décrit les paramètres et preuves `unreal_android_material_scene_v1`. Avec le hook runtime optionnel, quatre processus utilisent le même APK : référence, candidat, sonde visible, référence restaurée. Les états `passed`, `rejected_outputs`, `inconclusive` et les tentatives `error` restent dans `android_scene_validations`. La preuve porte sur les images déclarées et le hash natif résident ; elle conserve `benchmarked: false`, n’accorde aucun gain mesuré à la mémoire et ne promeut pas un override au cook de production.

Le paramètre objet facultatif `scene_plan`, partagé avec `unreal_android_run`, suit [AndroidScenePlan v1](UNREAL_ANDROID_SCENARIOS.md) : 1 à 16 cas nommés, positions/orientations/FOV/résolutions explicites. La CLI charge ce JSON avec `--scene-plan`. Le plan transféré, son SHA256 natif et tous les cas répétés sont revérifiés et exportés ; un ancien APK qui ignore la requête ne valide pas ce scénario. La mémoire conserve le hash du plan, la carte, le matériau et l’APK dans sa configuration de scène.

Le bloc facultatif `scene_plan.rendering` déclare ensemble `mobile_hdr`, `post_processing` et `tone_mapper`. HDR constitue une exigence du cook ; les autres valeurs sélectionnent les flags SceneCapture. L’entier facultatif `backbuffer_dither_bits` (0 à 32) demande l’amplitude de dither de quantification : 0 laisse Unreal sélectionner l’amplitude selon le format, une valeur positive correspond à `1 / (2^bits - 1)`. Il ne change pas le format BGRA8. Le harnais l’applique uniquement dans son processus avant l’échauffement et enregistre sa valeur effective ; un ancien APK qui ignore la demande est refusé. Le reçu natif `rendering_configuration` conserve les valeurs effectives, le chemin de shading mobile, le CVar multiview, le feature level et la source de capture. Le nouveau harnais ajoute `persistent_view_state` et les flags effectifs `capture_show_flags` (`anti_aliasing`, `temporal_aa`, `motion_blur`, `eye_adaptation`). Ces valeurs sont revérifiées, comparées entre rôles et conservées dans la configuration de mémoire. Les captures `FPostProcessMaterial*` exigent un plan HDR explicite avant d’initialiser le worker Android ; voir [UNREAL_ANDROID_POST_PROCESS.md](UNREAL_ANDROID_POST_PROCESS.md).

Un cas peut déclarer `temporal_frame_index` (entier 0 à 65535). Les deux indices de séquence de la vue sont alors configurés via l’API publique Unreal, uniquement pour la cible de capture possédée. Chaque sortie doit acquitter `temporal_replay` avec `frame_index`, `output_frame_index` et `view_setups: 10`. Cet acquittement de configuration ne constitue pas une lecture GPU séparée des uniformes. Les sorties répétées/restaurées et la sonde visible restent obligatoires. La vérification refuse les acquittements absents, incorrects ou non demandés ; le plan exact et ses indices restent dans les évaluations et les exports. Voir [UNREAL_ANDROID_TEMPORAL.md](UNREAL_ANDROID_TEMPORAL.md).

Le contexte raster v2 étendu en 0.4 inclut targets (MRT), clear/blend/masques par cible, samples/alpha_to_coverage et depth_stencil avec tests, opérations par face et sorties nommées facultatives. Le connecteur doit capturer ces valeurs exactes et déclarer les plans effectivement comparés. Les lectures depth/stencil MSAA et SV_StencilRef ne sont pas pris en charge ; une capture qui les exige doit être refusée ou réservée à une validation hôte explicite. Voir PROJECT_FORMAT_V2.md.

Le replay mesh 0.5 reste un pipeline graphics portable : stages mesh/pixel et amplification facultatif, draw.mesh_groups pour le lancement API. Les sorties et états raster sont inchangés. Les statistiques peuvent désormais signaler une paire non comparable (timestamps nuls) avec des gains null ; les intégrations doivent traiter ce statut sans convertir null en 0 %. Les extensions ray tracing et Unreal restent distinctes.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.


Les [campagnes Android préparées](UNREAL_ANDROID_CAMPAIGNS.md) ajoutent `unreal_android_campaign_create/run/inspect/export`. Chaque ligne nomme une expérience Material mobile vertex/pixel, un candidat compilé, une sonde distincte, un APK, une carte, un matériau et un plan optionnel. La création fige ces entrées ; `run` enchaîne les validations sans compilateur et conserve les tentatives. Un `validation_id` importe explicitement une preuve antérieure avec `origin: retained`, sinon la ligne reste à exécuter. Les résultats restent séparés par matériel, pilote, APK et configuration de rendu. Le même contrat est accessible par CLI, MCP/SDK et CyUI.


Les campagnes acceptent aussi `kind: global_compute` pour le Global Shader contrôlé `FCysfRuntimeProbeCS`, avec `baseline_apk` et `candidate_apk`. Elles alternent des lignes compute et Material sans recompilation. Le compute impose sept tailles, un oracle uint32 exact et 64 gardes, avec lien vers la référence originale passée. Les nouveaux reçus figent cette paire de compilations/APK dans une requête hachée ; les anciennes preuves restent relisibles et sont revérifiées. Voir le [contrat mixte](UNREAL_ANDROID_CAMPAIGNS.md).


`unreal_android_campaign_preview` vérifie les snapshots locaux puis expose les prochaines lignes selon `max_items` et `retry_errors`, les rôles/processus, sorties attendues, APK et besoins XR. Il partage la sélection du runner, sans ADB ni tentative enregistrée. Les hashes du plan et de l’état identifient cet aperçu ; `device_checked: false` empêche de le confondre avec une vérification du casque ou une mesure GPU. La CLI et CyUI proposent la même opération optionnelle.

## Declared Unreal compute input buffers

[`CyShaderForge.UnrealBufferComputePlan` v1](UNREAL_ANDROID_BUFFERS.md) declares 1–16 exact uint32 input/scalar cases for `FCysfBufferProbeCS`. `unreal_android_buffer_validate` accepts an Unreal experiment, compiled candidate, qualification APK and inline `compute_plan`. The original/candidate/restored trials use one APK and preserve compiler context/source/artifact/native identities, input-plan SHA256, hardware, raw outputs and 64 guards. Native RHI identities follow Unreal's compiled-code hash convention; they are not independent GPU bytecode attestations.

The Android campaign row `kind: buffer_compute` requires `apk` and `compute_plan`, rejects scene/XR/probe/tolerance/two-APK options, and uses the shared ledger, preview, memory and export contracts. CLI/CyUI file loaders additionally accept `compute_plan_file`, resolved relative to the row file; MCP/SDK supplies the inline object. Records are stored in `android_buffer_validations`, independently checked during inspection/export, and grouped by APK/input-plan/hardware configuration. `passed` verifies the declared cases only; it leaves the shader compiled, `benchmarked: false`, with no gain or production-cook authorization. A future Unreal connector can provide another resource ABI through a dedicated workload without changing the campaign orchestrator.

`CyShaderForge.UnrealTextureComputePlan` v1 adds literal complete R32_UINT Texture2D mip chains, dimensions, selected mip and scalar cases. [`unreal_android_texture_validate`](UNREAL_ANDROID_TEXTURES.md) and campaign `kind: texture_compute` use `FCysfTextureProbeCS`, fixed 8×8 groups and a guarded uint32 output buffer. Each selected mip is compared exactly, including partial dispatch groups. The buffer/texture adapters share the original/candidate/restored lifecycle but retain separate plan validators, native factories, raw verifiers, workload IDs, `android_texture_validations` history and configuration fingerprints. A mismatched plan type is rejected before device trials. The core still has no dependency on Unreal library/types.
