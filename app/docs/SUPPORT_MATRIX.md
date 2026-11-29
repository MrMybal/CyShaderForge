# Couverture des shaders — 0.19


[Current user manual · English](../../Documentation/Documentation.html#/en/pipelines/support) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/pipelines/support)

Le [runner Android/Meta Quest](QUEST.md) ajoute l’exécution Vulkan ARM64 via ADB. Compute, 21 scénarios raster, RayQuery et les chemins Unreal Android/XR nommés en fin de document ont été qualifiés sur Quest 3 / Adreno 740. La matrice desktop ne qualifie pas automatiquement d’autres chemins sur Android.

L’intégration [Unreal en scènes](UNREAL_SCENES.md) complète les profils contrôlés : substitution d’un shader résident dans le renderer, carte et dépendances sauvegardées, plusieurs vues, références répétées/restaurées et sonde obligatoire de contribution à l’image. Les shaders BasePass vertex/pixel, des globals vertex/pixel, un matériau éclairé et un post-traitement ont été exercés sur NVIDIA RTX 3090 et AMD Radeon Graphics intégré sous UE 5.5.4/D3D12. Chaque preuve conserve son binaire, son pilote et ses conditions exacts.

Le [profil UI Slate](UNREAL_UI_MATERIALS.md) a été exercé sur un matériau du projet UIMaterialLab sous UE 5.5.4/D3D12 et Vulkan SM5/SM6, sur ces deux GPU : pixel `TSlateMaterialShaderPSDefault` et vertex non instancié `TSlateMaterialShaderVSfalse`, trois dimensions/teintes/temps de jeu explicites, contrôles correct/incorrect/sonde, export et reprise MCP. Chaque niveau Vulkan vérifie une séquence mixte de quatre variantes en mode matériau isolé, sans charger la carte cible. Ce mode passe aussi le contrôle pixel D3D12 sur RTX 3090. Les références concordent entre workers aux instants déclarés. Les autres shaders UI, les widgets complets, les effets en temps réel non contrôlé et les chemins mobiles restent à qualifier ; aucun gain n’est mesuré par ce replay.

Le plugin a également été compilé et chargé sous UE 5.6.1, 5.7.4 et 5.8.3 ; catalogue, capture et compilation d’un Global compute y sont vérifiés. Cela ne qualifie pas automatiquement leurs scènes ni leur cook. UE 5.8 utilise le nouveau hash shader de 64 bits ; les empreintes SHA256 des fichiers restent inchangées.

Le [cook audité et le contrôle runtime](UNREAL_COOK.md) utilisent un moteur source privé. Consulter le [rapport actuel](../../data/reports/unreal019/VALIDATION.md) pour distinguer les étapes réellement exécutées des commandes disponibles. Les sections suivantes décrivent les qualifications historiques de leurs versions respectives.

L’extension Unreal 0.18 ajoute les [Texture2DArray à plusieurs couches](UNREAL_MATERIAL_ARRAYS.md) dans un profil point/mip zéro contrôlé. Les autres filtres/mips de tableaux et les ressources de scène restent à qualifier.

L’extension Unreal 0.17 ajoute un [profil trilinéaire à LOD fractionnaires explicites](UNREAL_MATERIAL_TRILINEAR.md), sur une grille UV déclarée. Les dérivées implicites et les scènes arbitraires restent à qualifier.

L’extension Unreal 0.16 ajoute le [filtrage bilinéaire et les mips entiers explicites](UNREAL_MATERIAL_MIPS.md) dans un profil contrôlé à UV sur grille. Il conserve son identité à côté du profil trilinéaire 0.17.

L’extension Unreal 0.15 ajoute un [workload Material texturé](UNREAL_MATERIAL_TEXTURES.md) : Texture2D linéaires half, filtrage point, mip 0 et adressage wrap/clamp. Le profil point reste disponible à côté du profil bilinéaire 0.16 ; les matériaux et scènes arbitraires demandent leurs propres scénarios hôtes.

L’extension Unreal 0.14 ajoute un [matériau contrôlé à paramètres scalaires et vectoriels](UNREAL_MATERIAL_INPUTS.md), avec plusieurs entrées par variante. Les ressources textures et les passes Material/Mesh arbitraires exigent encore leurs scénarios hôtes.

L’extension Unreal 0.13 ajoute des [workloads raster et Material contrôlés](UNREAL_RASTER.md), distincts de la validation de matériaux arbitraires en scènes.

Pour Unreal, voir les [workloads et lots 0.11](UNREAL_WORKLOADS.md) et la [compilation ciblée 0.12](UNREAL_TARGETS.md). La compilation Windows des cibles Vulkan Android est distincte d’une exécution sur Quest ; les qualifications mobiles actuelles figurent en fin de document.

La couverture complète des familles de shaders est un objectif du produit. La prise en charge est décrite par **compilation**, **exécution**, **validation des sorties** et **mesures GPU**, pour ne pas présenter une compilation réussie comme une optimisation validée. `cysf capabilities --backend vulkan --adapter 0` et l’onglet CyUI **Prise en charge** exposent ces distinctions avec le GPU réellement sélectionné.

| Famille HLSL | Compilation DXIL / SPIR-V | Exécution, validation, benchmark dans le contrat actuel |
|---|---|---|
| Compute | Oui | Oui, dispatchs et ressources du projet |
| Vertex / pixel | Oui | Oui, pipeline raster hors écran |
| Geometry | Oui | Oui, relié aux autres étapes raster |
| Hull / domain | Oui | Oui, pipeline de tessellation et patchs |
| Mesh / amplification | Oui | Oui, pipeline mesh + pixel, amplification facultatif, groupes directs et ressources du projet |
| Ray tracing inline (RayQuery en compute) | Oui | Oui, triangles opaques, instances, masques et sorties comparées ; GPU compatible requis |
| Bibliothèque ray tracing : raygeneration, miss, closesthit, anyhit, intersection, callable | Oui | Oui, pipelines dédiés DXR/Vulkan, shader tables et AS natives ; triangles et AABB procédurales |
| Matériaux et permutations Unreal | Le HLSL exporté peut utiliser la chaîne de compilation | Connecteur Unreal et validation en scènes dans la phase moteur distincte |

L’exécution reste soumise aux fonctionnalités du GPU et au contexte décrit. Les capacités physiques geometry/tessellation, sous-groupes, types numériques et formats sont vérifiées ; aucun périphérique logiciel n’est choisi en secours. Un shader utilisant une fonctionnalité extérieure au contrat est rejeté avec un diagnostic. Les shaders déjà compilés d’un jeu ne deviennent pas automatiquement des projets exécutables : les ressources et l’état du pipeline doivent aussi être reconstruits.

## Ressources implémentées

- StructuredBuffer/RWStructuredBuffer : scalaires, vecteurs et structures de champs numériques avec stride et offsets explicites. Les sorties des structures sont comparées champ par champ ; le padding ne constitue pas une valeur de shader.
- ByteAddressBuffer/RWByteAddressBuffer et Buffer/RWBuffer typés.
- Constant buffers supplémentaires, avec registre et espace ; les constantes b0 du format v1 restent utilisables.
- Textures 1D, 2D, 3D, tableaux et cube maps en lecture ; vues de textures en écriture avec un mip. Les vues de lecture peuvent exposer plusieurs mips.
- Samplers point/linear, adressage clamp/repeat/mirror, limites de LOD.
- Vertex buffers et index buffers uint16/uint32 pour les dessins indexés, attributs et entrées par instance.
- Espaces de registres explicites et mapping Vulkan documenté dans [PROJECT_FORMAT_V2.md](PROJECT_FORMAT_V2.md).

Les formats disponibles couvrent r/rg/rgba float32, uint32, sint32, float16, uint16, sint16 et les variantes 8 bits entières/normalisées. Le device doit accepter le format pour l’usage demandé. Cette liste de chemins implémentés n’est pas une affirmation que chaque combinaison a été qualifiée sur tous les GPU ; les rapports indiquent les scénarios réellement exécutés.

## Contexte raster actuel

Le pipeline décrit tous les shaders liés, les attributs de sommets, les buffers, la topologie, le nombre de sommets/indices/instances, les patchs de tessellation et une à huit cibles couleur. Les états par cible incluent clear, blending et masque d’écriture. Profondeur/stencil, référence et opérations par face sont rejoués ; les plans demandés sont récupérés en float32/uint8 en simple échantillon. Le MSAA couleur (1/2/4/8 selon le GPU) peut utiliser depth/stencil et alpha-to-coverage. Chaque essai rend une image hors écran, récupère les octets sans le padding des row pitches API et compare les sorties observables. Une variante modifie le seul fichier source sélectionné ; les étapes liées restent immuables et sont exportées avec le résultat.

Le benchmark mesure le draw et la terminaison des écritures shader/cibles couleur/profondeur. Clear, resets, résolution MSAA couleur, transferts, compilation et création de pipeline sont exclus. Le temps mural de résolution est conservé séparément. Les timings Vulkan incluent la passe de rendu hors écran ; leur portée est conservée dans chaque mesure. Les comparaisons de variantes se font dans le même backend et le même contexte. Aucun gain de frame ou de jeu n’en découle sans mesure dans l’hôte.

## Extensions encore nécessaires à la couverture générale

1. Résolution/lecture MSAA profondeur-stencil, export SV_StencilRef, séquences mixtes compute/raster, vues et dépendances avec changements de bindings.
2. Ressources avancées : indexation non uniforme/bindless, compteurs Append/Consume, vues et aliasing complexes, formats compressés et profondeur.
3. Ray tracing : descripteurs locaux, géométries dynamiques ou multiples dans un BLAS ; mesh indirect/multiview et autres fonctionnalités optionnelles.
4. Connecteur Unreal : étendre les preuves nommées à d’autres permutations, ressources, passes et fournisseurs de shader maps, ainsi qu’à leurs scènes et cooks représentatifs.
5. Élargir la qualification Android/ARM64 à d’autres GPU et scènes mobiles : les chemins Quest 3 qualifiés sont détaillés ci-dessous.

Les sources indépendantes des moteurs, le format v2, le contrat backend et les opérations CyToolsCore permettent ces extensions sans réécrire la gestion des expériences ou les agents IA. Les rapports historiques 0.1/0.2/0.3/0.4 restent des preuves de leurs versions respectives ; après modification du cœur ou des workers, créer une nouvelle expérience.

## Qualification mesh 0.5

Les exemples de app/demo/mesh/ exercent mesh et amplification avec payloads, groupes directs 3D, grilles, attributs par primitive/SV_CullPrimitive, lectures SRV, écritures UAV, MSAA et depth/stencil. Le groupe selected_stage est contrôlé contre allow_thread_group_change. Les scènes qualifiées utilisent des triangles et un seul viewport. Les mesures sous la résolution des timestamps sont marquées non comparables et ne produisent aucun gain numérique. Voir PROJECT_FORMAT_V2.md et data/reports/mesh/VALIDATION.md pour les preuves réelles par configuration.

## Trois jalons 0.6

Tableaux de buffers/textures/samplers/constantes, chaînes de 2 à 16 passes compute avec allocations persistantes et barrières, et RayQuery compute avec BLAS/TLAS natifs. Voir [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md) et data/reports/advanced/VALIDATION.md. La validation des ressources RayQuery raster/mesh est encore à compléter.

## Trois jalons 0.7

Les six étapes ray tracing sont exécutables dans le [contrat dédié](RAY_PIPELINES.md) : un groupe hit, un miss, un callable facultatif, géométries statiques triangles ou AABB. Les six démonstrateurs et leurs variantes correctes/incorrectes sont dans app/demo/ray-pipelines/. La [qualification conservée](../../data/reports/ray-pipelines/VALIDATION.md) précise les GPU et cas réellement vérifiés. Les anciennes preuves restent rattachées à leur version du cœur.

## Trois jalons 0.8

Indices uint16/uint32 avec contrôle de bornes, bibliothèques nommées et tables de plusieurs groupes/enregistrements, puis constantes locales uint32 par shader record. Voir [RAY_SCENES.md](RAY_SCENES.md) et la [qualification 0.8](../../data/reports/ray-scenes/VALIDATION.md). Les limites de contrat restent explicites ; ces extensions ne rendent pas automatiquement exécutable un shader cooked sans ses ressources et son état moteur.


## Passerelle Unreal 0.9

Le [plugin Unreal](UNREAL.md) ajoute le catalogue des familles et des compilations natives à la CLI, à CyToolsCore MCP/SDK et à CyUI. Une capture de compilateur ne constitue pas automatiquement un replay autonome. UE 5.5 est la première cible réelle ; le cook patché et les versions 5.6–5.8 restent à qualifier. Les preuves historiques 0.8 conservent leurs identités et ne sont pas réécrites.

## Android / Quest : qualification actuelle

Le [runner Android](QUEST.md) utilise le contrat Vulkan commun, avec capacités du GPU réel. Sur Quest 3 / Adreno 740, 21 scénarios raster (vertex/pixel/geometry/hull/domain, textures, index, MRT, blending, depth/stencil, MSAA) et le démonstrateur RayQuery ont été exécutés avec sorties vérifiées et mesures GPU. Ce pilote n’expose pas mesh/amplification ni les pipelines ray tracing dédiés ; ces chemins sont refusés sans émulation.

Le [harness Unreal Android/OpenXR](UNREAL_ANDROID.md) dispose de preuves UE 5.5.4 distinctes : cook Android_ASTC, compilation mobile exacte, APK Global Shader original/correct/incorrect avec oracle CPU et gardes, historique exportable, puis trois vues de scène répétées en vraie session XR avec timestamps GPU et temps de frame. Les séries instables sont conservées.

Le [validateur Material mobile](UNREAL_ANDROID_MATERIAL.md) qualifie les BasePass vertex et pixel de `M_Surface`, `FLocalVertexFactory`, permutation 0, `SF_VULKAN_ES31_ANDROID`, dans trois vues fixes : variante correcte binaire distincte acceptée, variante incorrecte rejetée, sonde visible et original restauré. Le hook optionnel de bibliothèque cooked utilise un seul APK de développement et conserve les identités natives, sans autorisation de cook de production. Le cycle MCP avec mémoire, export, nettoyage et réouverture est vérifié. Les autres configurations d’éclairage, vertex factories/permutations, Niagara et versions moteur supplémentaires demandent leurs propres preuves mobiles. Aucune amélioration de performances n’est revendiquée ; la présence d’un shader dans un catalogue ne démontre pas son exécution représentative.

L’extension [plans de caméras Android](UNREAL_ANDROID_SCENARIOS.md) qualifie aussi les chemins BasePass pixel et vertex de `M_Lit` sous UE 5.5.4 sur Quest 3, avec quatre vues nommées et tailles paysage/portrait, référence répétée/restaurée, bonne variante acceptée et mauvaise variante rejetée. Le scénario sans lumière précalculée emploie `FNoLightMapPolicy` ; les autres politiques présentes dans sa shader map ne sont pas déclarées couvertes. L’inventaire couvre désormais les matériaux des composants Mesh et les blendables des volumes de post-process ; cet inventaire seul ne prouve pas leur contribution. Le cœur accepte 1 à 16 caméras explicites et la qualification conserve une portée par plan/APK/matériau.

Le jalon [post-process mobile HDR](UNREAL_ANDROID_POST_PROCESS.md) qualifie `FPostProcessMaterialPS` de `M_PostProcess_RGB` et `FPostProcessMaterialVS` de `M_PostProcess_UV`, sans vertex factory, permutation 0, sous UE 5.5.4 sur Quest 3. Quatre vues vérifient les bonnes/mauvaises variantes et les sondes visibles, avec zéro écart BGRA8 pour les bonnes variantes et restauration stable. Le premier profil conserve Mobile HDR, post-processing, état de vue persistant et flags effectifs ; le tonemapper filmique et les effets temporels sont désactivés. Les autres entrées/positions de blendable et les profils stéréo/XR exigent leurs propres preuves. Aucun gain n’est revendiqué.

Le profil suivant qualifie aussi ces mêmes chemins avec le **tonemapper filmique actif** et une amplitude de dither déclarée par `backbuffer_dither_bits: 32`. Ce réglage modifie uniquement l’amplitude, sans changer le format BGRA8 ni les tolérances. Les bonnes/mauvaises variantes et sondes passent les quatre vues ; la configuration reste distincte dans les preuves et la mémoire. Le dither automatique, les autres entrées/positions de blendable et la stéréo/XR ne sont pas qualifiés par ce résultat.

L’extension [indices temporels déclarés](UNREAL_ANDROID_TEMPORAL.md) qualifie ensuite le dither automatique (`backbuffer_dither_bits: 0`) pour ces mêmes shaders pixel/vertex sous UE 5.5.4 sur Quest 3, avec quatre vues aux indices 0 et 3, soit huit cas. Un passage non mesuré sur tout le plan précède les références. Bonnes variantes acceptées avec écart BGRA8 nul, mauvaises variantes rejetées et sondes visibles dans tous les cas ; le reçu acquitte les indices et les dix configurations de vue par sortie. Le temps du monde, la simulation, les autres indices et les profils XR ne sont pas qualifiés par ce résultat.


Le [gestionnaire de campagnes Quest](UNREAL_ANDROID_CAMPAIGNS.md) orchestre 1 à 16 lignes Material mobile vertex/pixel déjà compilées. Les tests logiciels couvrent séquence, reprise, erreurs, annulation, export portable et séparation des configurations. Un cycle MCP hors ligne peut réutiliser les preuves GPU antérieures uniquement avec la provenance explicite `retained`. Ce jalon ne qualifie pas un nouveau passage physique de campagne, les autres familles/stages Unreal ni de nouveaux gains.


Le gestionnaire de campagnes dispose désormais de deux adaptateurs mélangeables : Material mobile vertex/pixel et `FCysfRuntimeProbeCS` Global compute contrôlé. Le compute compare les APK original/candidat à un oracle entier exact sur sept tailles avec gardes ; ses paramètres de scène sont refusés. Cela ne qualifie pas les ressources arbitraires des autres Global Shaders/Niagara. Les essais physiques antérieurs restent distingués des nouveaux passages de campagne.


Une nouvelle campagne physique non-XR est maintenant qualifiée sur Quest 3 / Adreno 740 et UE 5.5.4 : six contrôles compute/pixel/vertex, vingt processus, trois bonnes variantes acceptées et trois mauvaises rejetées, avec export après deux lignes et reprise. Les preuves utilisent `origin: run` et des identifiants nouveaux ; les 256 images et 28 buffers sont revérifiés à la réouverture. L’aperçu optionnel du lancement fonctionne sans ADB ni mutation de l’historique. La portée reste celle des fixtures contrôlées ; aucun gain ni nouvelle couverture XR/générique n’est attribué.

The [declared compute-buffer workload](UNREAL_ANDROID_BUFFERS.md) adds `FCysfBufferProbeCS`, explicit uint32 input arrays and multiplier/addend/xor parameters under UE 5.5.4 / Vulkan on Quest 3. One APK runs original/candidate/restored trials; nine cases include empty input, integer boundaries/overflow and partial workgroups. A distinct correct groupshared variant passes, a wrong-output variant is rejected in eight nonempty cases, and a guard-writing variant is rejected in all nine. The fresh campaign retains 81 buffers; a separate actual MCP validation retains 27 more and passes memory/export/cleanup/reopen. The `buffer_compute` adapter, CLI and CyUI support this fixed ABI. Floating point/texture/arbitrary Global or Niagara resources, additional Unreal versions and kernel performance comparisons remain separate qualifications.

The subsequent [compute-texture workload](UNREAL_ANDROID_TEXTURES.md) qualifies `FCysfTextureProbeCS` with R32_UINT Texture2D complete mip chains, explicit mip selection, fixed 8×8 groups and guarded buffer outputs on the same UE 5.5.4 / Quest 3 Vulkan configuration. Twelve cases cover 1×1, rows/columns, odd extents, partial groups, intermediate/terminal mips and integer overflow. Correct groupshared code passes; wrong-output, preceding-mip and guard-writing controls are rejected. Twelve campaign trials retain 144 buffers and three additional actual MCP trials retain 36; export/resume/cleanup/reopen and CyUI are checked. The new `texture_compute` row uses the shared lifecycle with its own oracle and configuration identity. Filtering, floating point, texture arrays/UAV texture outputs and arbitrary Global/Niagara ABIs remain unqualified; no performance gain is claimed.
