# Backend Vulkan 0.6


[Current user manual · English](../../Documentation/Documentation.html#/en/pipelines/vulkan) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/pipelines/vulkan)

Le backend Windows x64 exécute réellement les compute shaders HLSL sur Vulkan 1.2. Le même orchestrateur gère les tests, la validation, les comparaisons appariées, l’historique et les connecteurs CyToolsCore. Le HLSL et le format de projet v1 restent communs avec D3D12 ; seule la valeur `backend` change. Chaque backend possède ses expériences et classements.

La version 0.3 ajoute les ressources du [format v2](PROJECT_FORMAT_V2.md) et le replay graphique hors écran vertex/pixel/geometry/hull/domain. Le [tableau de couverture](SUPPORT_MATRIX.md) distingue ce replay de la compilation seule des autres familles. Les descriptions de buffers scalaires ci-dessous rappellent le contrat v1 ; les projets v2 ne sont pas limités à ces ressources.

## Installation et utilisation

Le système doit posséder un pilote Vulkan 1.2 avec `vulkan-1.dll`, un GPU matériel et une queue compute capable de timestamps. Le worker n’utilise pas de surface, fenêtre, swapchain ou GPU logiciel. Un GPU intégré convient. Les limites réelles du GPU sont contrôlées ; le nom du fabricant n’autorise aucune fonctionnalité implicitement.

```powershell
powershell -ExecutionPolicy Bypass -File .\app\scripts\setup-vulkan.ps1
powershell -ExecutionPolicy Bypass -File .\app\scripts\build.ps1
.\runtime\python\Scripts\cysf.exe devices --backend vulkan
powershell -ExecutionPolicy Bypass -File .\app\scripts\demo.ps1 -Backend vulkan -Adapter 0
```

Le setup utilise les révisions figées de Vulkan-Headers et SPIRV-Reflect dans `app/dependencies.lock.json`. Il télécharge le DXC Microsoft officiel v1.9.2609, vérifie le SHA-256 de l’archive et l’extrait dans le runtime privé. Le DXC Windows SDK reste utilisé pour D3D12. `CYSF_DXC_SPIRV` peut désigner un autre DXC avec sa DLL ; son identité effective est enregistrée. Le SDK Vulkan complet et une bibliothèque d’import Vulkan ne sont pas nécessaires à la compilation : les fonctions sont chargées depuis le loader système.

Dans CyUI, ouvrir `app/demo/project.vulkan.cysf.json` ou choisir Vulkan dans le projet et enregistrer avant le lancement. Le catalogue MCP/SDK expose `devices.backend`, et `run.backend` vaut `auto` par défaut. L’expérience mémorise son backend ; `candidate`, `propose` et `optimize` le relisent automatiquement. Aucun fournisseur LLM distinct n’est nécessaire.

## Compilation et contrat des ressources

DXC reçoit `-spirv -fspv-target-env=vulkan1.2`, le profil compute, le point d’entrée, les options/définitions du projet et les décalages de binding suivants :

| HLSL space0 | Set Vulkan | Binding | Type Vulkan |
|---|---:|---:|---|
| `tN` (0 à 31) | 0 | N | Storage buffer en lecture |
| `uN` (0 à 31) | 0 | 32+N | Storage buffer en lecture/écriture |
| `b0` | 0 | 64 | Uniform buffer |

Les ressources v1 sont des StructuredBuffer/RWStructuredBuffer scalaires uint32/int32/float32 avec stride 4. Les constantes sont jusqu’à 32 DWORDs, padding HLSL inclus. Push constants, specialization constants, descriptors en tableaux, compteurs, autres sets, textures et samplers sont refusés. Les annotations Vulkan qui contredisent le mapping sont refusées par réflexion. Les ressources déclarées mais éliminées par DXC peuvent rester dans le layout hôte.

En v2, les textures et samplers, buffers structurés/vectoriels/bruts/typés, constant buffers, vertex/index buffers et espaces supplémentaires sont implémentés. Le mapping devient `space -> set`, `tN -> N`, `uN -> 32+N`, `bN -> 64+N`, `sN -> 96+N`, dans les limites du device. Push/spec constants et tableaux de descripteurs restent exclus du contrat actuel.

Les projets v2 utilisent le layout HLSL de DXC lorsque scalarBlockLayout est disponible et activé, pour conserver notamment les float3 de stride 12. Cette capacité et les options effectives sont enregistrées. Le bloc compiler.binding_map de l’environnement rappelle les valeurs par défaut du contrat v1 ; les commandes DXC enregistrées par étape et les espaces du projet décrivent les bindings effectifs v2.

DXC conserve sa validation SPIR-V ; aucune option permettant de la désactiver n’est acceptée. SPIRV-Reflect vérifie le contrat du projet, le point d’entrée et les groupes statiques ; cette bibliothèque ne constitue pas un validateur SPIR-V général. Le worker vérifie aussi le dtype, le caractère lecture/écriture, la taille de constants, les limites de groupe/dispatch, la mémoire groupshared et les capacités requises. Les capacités non activées ou non implémentées sont rejetées avec un diagnostic.

Sans approximation autorisée, `-Gis` reste imposé. Les modes SPIR-V de préservation NaN/Inf/zéro signé sont vérifiés par largeur flottante contre les propriétés Vulkan du GPU. Les capacités float64/int64/int16, float16/int8 et storage16/storage8 sont contrôlées par rapport aux features interrogées et activées. `-enable-16bit-types` exige l’autorisation de précision du projet et un profil compatible ; les capacités non prises en charge sont rejetées avant le dispatch. Les opérations de wave doivent respecter les sous-groupes réellement exposés pour l’étape exécutée.

Références des contrats : [DXC SPIR-V](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/SPIR-V.rst), [requêtes Vulkan](https://docs.vulkan.org/spec/latest/chapters/queries.html), [float controls Vulkan](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceFloatControlsProperties.html), [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect).

## Exécution et mesures

Le worker crée une instance et un device par essai isolé, choisit explicitement l’adaptateur matériel, alloue les storage buffers avec préférence device-local et les buffers hôte compatibles avec le device. Flush/invalidate sont exécutés si la mémoire hôte n’est pas cohérente. Un uniform buffer porte b0. Les barrières de transfert, compute et lecture hôte sont explicites.

Les images v2 utilisent un tiling optimal et des copies de sous-ressources explicites ; les vues et usages sont contrôlés contre les formats/limites du device. Le replay graphique crée une passe et un framebuffer hors écran, conserve les étapes liées et utilise une hauteur de viewport négative pour respecter l’orientation de clip-space du contexte D3D12. Il mesure une passe/draw et la fin des écritures shader/cible ; clear et transferts terminent dans des soumissions distinctes. Les preuves de ce replay ne remplacent pas les scènes d’un moteur.

Chaque échantillon réinitialise les UAV, puis attend la fin de cette soumission. Une seconde soumission mesure un dispatch avec timestamps TOP_OF_PIPE et BOTTOM_OF_PIPE, plus la terminaison des écritures storage. L’upload initial, les resets, le readback, la compilation et la création de pipeline sont hors intervalle GPU. Les temps muraux hôte correspondants restent séparés. Le delta timestamp utilise les bits valides de la queue et `timestampPeriod` en nanosecondes ; le rapport conserve les échantillons en microsecondes.

Échauffements, répétitions, alternance AB/BA, critères de dispersion/gain et vérification des sorties après benchmark sont communs à D3D12. La mesure inclut le coût du dispatch et de ses écritures ; elle ne mesure ni un frame Unreal ni une application complète. Les implémentations D3D12/Vulkan et compilateurs diffèrent : les preuves de gain comparent une variante à son original dans le même backend.

Les rapports identifient nom, vendor/device ID, type intégré/discret, device/driver UUID, LUID disponible, driverName/driverInfo et version brute, API device/loader, famille de queue, période timestamp, limites, sous-groupes, modes flottants, compilateur/worker/cœur par hash et conditions déclarées. Les layers disponibles et variables d’environnement de layers sont conservés. Une modification de cette configuration exige une nouvelle expérience.

Une fence attend au plus 15 secondes. Le ProcessWorker CyToolsCore impose aussi le délai global et gère l’annulation. Après timeout/device lost, le worker laisse son processus se terminer sans attendre indéfiniment le GPU ni détruire des ressources encore soumises. Aucun GPU logiciel ou autre adaptateur n’est choisi en secours.

## Validation de l’API et diagnostic

`--debug` exige `VK_LAYER_KHRONOS_validation` ; il échoue clairement si cette couche n’est pas installée/configurée. La couche est facultative pour une utilisation normale. Pour une installation privée de couches officielles, `VK_LAYER_PATH` doit pointer vers leur manifeste, et la validation de synchronisation peut être activée avec `VK_LAYER_ENABLES=VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT`. Les diagnostics sont conservés et une erreur de validation rejette l’essai. Les mesures avec layers constituent une configuration distincte ; ne pas les comparer à un essai sans layers.

Les tests automatisés sont exécutables avec `CYSF_GPU_TEST=1`, `CYSF_TEST_BACKEND=vulkan` et `CYSF_TEST_ADAPTER` explicite. Les contrôles de réflexion sans dispatch portent le marqueur `vulkan`. Le démonstrateur conserve une variante correcte et rejette la variante volontairement fausse avant benchmark. Les preuves retenues sont dans `data/reports/vulkan/`.

## Portabilité restante

Le code natif évite les objets DirectX, mais la distribution compilée et testée est Windows x64. Intel, Linux, Windows ARM64 et Android/Adreno/Quest ne sont pas qualifiés ici. Un worker Android et un transport vers le casque restent nécessaires pour Quest, avec OS/runtime XR, température et conditions thermiques dans les rapports. L’intégration Unreal et les extensions de ressources/états décrites dans la matrice restent distinctes.

Le replay raster 0.4 ajoute plusieurs attachments couleur, blending indépendant (fonctionnalité du GPU interrogée/activée), depth/stencil D32/D32S8, copies séparées des aspects et MSAA couleur résolu hors de l’intervalle GPU mesuré. Les usages et sampleCounts sont vérifiés avec vkGetPhysicalDeviceImageFormatProperties. Les images/ressources sont possédées par Session jusqu’à la fin des soumissions, avec barrières de clear, attachment, résolution et lecture. Les plans depth/stencil MSAA ne sont pas récupérés.

Depuis 0.5, VK_EXT_mesh_shader est interrogé et activé pour les fonctionnalités mesh/task disponibles. Les dimensions des groupes API et numthreads suivent les limites mesh/task propres au device. Les bindings exposent ces étapes et les synchronisations graphics incluent les écritures de leurs ressources. La création du pipeline omet l’input assembler classique ; le rendu utilise vkCmdDrawMeshTasksEXT. Les sorties partagent la validation et les transferts raster. Les signatures de payload sont comparées avant lancement. VK_NV_mesh_shader seul, mesh indirect, multiview et mesh queries ne sont pas activés.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.
