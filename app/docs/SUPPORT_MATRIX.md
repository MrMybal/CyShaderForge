# Couverture des shaders — 0.19

L’intégration [Unreal en scènes](UNREAL_SCENES.md) complète les profils contrôlés : substitution d’un shader résident dans le renderer, carte et dépendances sauvegardées, plusieurs vues, références répétées/restaurées et sonde obligatoire de contribution à l’image. Les shaders BasePass vertex/pixel, des globals vertex/pixel, un matériau éclairé et un post-traitement ont été exercés sur NVIDIA RTX 3090 et AMD Radeon Graphics intégré sous UE 5.5.4/D3D12. Chaque preuve conserve son binaire, son pilote et ses conditions exacts.

Le plugin a également été compilé et chargé sous UE 5.6.1, 5.7.4 et 5.8.3 ; catalogue, capture et compilation d’un Global compute y sont vérifiés. Cela ne qualifie pas automatiquement leurs scènes ni leur cook. UE 5.8 utilise le nouveau hash shader de 64 bits ; les empreintes SHA256 des fichiers restent inchangées.

Le [cook audité et le contrôle runtime](UNREAL_COOK.md) utilisent un moteur source privé. Consulter le [rapport actuel](../../data/reports/unreal019/VALIDATION.md) pour distinguer les étapes réellement exécutées des commandes disponibles. Les sections suivantes décrivent les qualifications historiques de leurs versions respectives.

L’extension Unreal 0.18 ajoute les [Texture2DArray à plusieurs couches](UNREAL_MATERIAL_ARRAYS.md) dans un profil point/mip zéro contrôlé. Les autres filtres/mips de tableaux et les ressources de scène restent à qualifier.

L’extension Unreal 0.17 ajoute un [profil trilinéaire à LOD fractionnaires explicites](UNREAL_MATERIAL_TRILINEAR.md), sur une grille UV déclarée. Les dérivées implicites et les scènes arbitraires restent à qualifier.

L’extension Unreal 0.16 ajoute le [filtrage bilinéaire et les mips entiers explicites](UNREAL_MATERIAL_MIPS.md) dans un profil contrôlé à UV sur grille. Il conserve son identité à côté du profil trilinéaire 0.17.

L’extension Unreal 0.15 ajoute un [workload Material texturé](UNREAL_MATERIAL_TEXTURES.md) : Texture2D linéaires half, filtrage point, mip 0 et adressage wrap/clamp. Le profil point reste disponible à côté du profil bilinéaire 0.16 ; les matériaux et scènes arbitraires demandent leurs propres scénarios hôtes.

L’extension Unreal 0.14 ajoute un [matériau contrôlé à paramètres scalaires et vectoriels](UNREAL_MATERIAL_INPUTS.md), avec plusieurs entrées par variante. Les ressources textures et les passes Material/Mesh arbitraires exigent encore leurs scénarios hôtes.

L’extension Unreal 0.13 ajoute des [workloads raster et Material contrôlés](UNREAL_RASTER.md), distincts de la validation de matériaux arbitraires en scènes.

Pour Unreal, voir les [workloads et lots 0.11](UNREAL_WORKLOADS.md) et la [compilation ciblée 0.12](UNREAL_TARGETS.md). La compilation Windows des cibles Vulkan Android est distincte d’une exécution sur Quest ; les scènes Material/Mesh et le cook réel restent à qualifier.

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
4. Connecteur Unreal : contexte exact de compilation, permutations, ressources représentatives, application durable pendant le cook, validation dans les scènes.
5. Distribution et qualification Android/ARM64 pour Adreno/Quest, avec contexte XR et conditions thermiques.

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
