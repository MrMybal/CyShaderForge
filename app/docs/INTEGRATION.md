# Contrat d’intégration v1

Le parcours Unreal actuel est décrit dans [UNREAL_SCENES.md](UNREAL_SCENES.md) et [UNREAL_COOK.md](UNREAL_COOK.md) : bundles de scènes, shader maps et pipelines, preuves de contribution, MCP/SDK, application durable dans la configuration du projet, audit du cook et contrôle facultatif du runtime. Le [rapport de qualification](../../data/reports/unreal019/VALIDATION.md) précise les versions et scénarios vérifiés. Les objectifs initiaux et qualifications historiques ci-dessous restent rattachés à leurs versions.

## Frontière du cœur

Un connecteur produit un dossier `project.cysf.json` conforme au schéma v1 ou [v2](PROJECT_FORMAT_V2.md), puis consomme un dossier d’export. Le format du reçu d’intégration reste v1. Aucune bibliothèque Unreal, aucun `FString`, `FShader`, objet UObject ou RHI ne traverse cette frontière. Le protocole Python [HostConnector](../cyshaderforge/integration.py) documente quatre opérations : exporter le contexte, prévisualiser les changements, appliquer une modification revue, valider dans l’hôte. Le [plugin et la passerelle Unreal 0.9](UNREAL.md) sont maintenant livrés pour les captures et compilations natives. Le replay autonome et les captures de compilateur ont des contrats distincts ; le cook via hook moteur reste à qualifier.

Le contrôle peut se faire par le SDK, JSONL, le service HTTP local authentifié ou MCP de CyToolsCore. Les opérations métier sont décrites par `CyTool.json`, avec leurs schémas de paramètres et de résultats. Les identités, sessions, délais et annulations appartiennent au transport CyToolsCore, jamais à un paramètre métier `clientId`.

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

Pour les matériaux, une extension future pourra conserver un override durable du HLSL généré, appliqué à la compilation pendant le cook, sans modifier le graphe du matériau. Cet override devra être indexé par source/contexte/permutation exacts, invalidé après changement et réintégré par la chaîne de compilation Unreal ; substituer seulement un binaire compilé ne fournit pas ce mécanisme. Cette voie est codée dans l’extension RenderCore 0.9 et reste à activer/recompiler et valider dans un cook réel ; voir UNREAL.md.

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

Pour Quest/Snapdragon, distinguer CPU ARM64 et GPU Adreno. Un worker Android/Vulkan et un transport vers le casque seront nécessaires, avec version OS/runtime XR et état thermique du casque dans les mesures. Les workers Windows x64 de cette livraison ne mesurent pas un Quest.

Le contexte raster v2 étendu en 0.4 inclut targets (MRT), clear/blend/masques par cible, samples/alpha_to_coverage et depth_stencil avec tests, opérations par face et sorties nommées facultatives. Le connecteur doit capturer ces valeurs exactes et déclarer les plans effectivement comparés. Les lectures depth/stencil MSAA et SV_StencilRef ne sont pas pris en charge ; une capture qui les exige doit être refusée ou réservée à une validation hôte explicite. Voir PROJECT_FORMAT_V2.md.

Le replay mesh 0.5 reste un pipeline graphics portable : stages mesh/pixel et amplification facultatif, draw.mesh_groups pour le lancement API. Les sorties et états raster sont inchangés. Les statistiques peuvent désormais signaler une paire non comparable (timestamps nuls) avec des gains null ; les intégrations doivent traiter ce statut sans convertir null en 0 %. Les extensions ray tracing et Unreal restent distinctes.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.
