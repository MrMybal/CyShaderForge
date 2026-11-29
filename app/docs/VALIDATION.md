# Livraison et validation


[Current user manual · English](../../Documentation/Documentation.html#/en/results/scope) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/results/scope)

La version 0.3 étend les ressources et les étapes raster. Sa couverture et ses limites sont définies dans [SUPPORT_MATRIX.md](SUPPORT_MATRIX.md), avec qualification réelle dans `data/reports/support/`. Les lignes ci-dessous qui décrivent 0.1/0.2 conservent la portée de ces versions ; leurs preuves et hashes restent inchangés.

Les preuves historiques D3D12 0.1 restent dans `data/reports/validation-summary.json` et `data/reports/VALIDATION.md`. L’extension 0.2 possède ses propres preuves dans [data/reports/vulkan/VALIDATION.md](../../data/reports/vulkan/VALIDATION.md) et les rapports portables `vulkan/nvidia/` et `vulkan/amd/`. Les rapports de chaque expérience comprennent les hashes des sources, de DXC, du worker et du cœur, le pilote, les cas vérifiés et les échantillons GPU bruts. Les mesures historiques ne sont pas réattribuées à la nouvelle implémentation.

Le périphérique AMD Radeon(TM) Graphics testé est un **iGPU**, selon la précision fournie par l’utilisateur le 4 novembre 2026. Les mesures concernent ce GPU intégré ; cette annotation ne modifie pas les preuves DXGI ou les échantillons d’origine.

## Implémenté

- Deux workers C++20 Windows x64 D3D12 et Vulkan 1.2 sur adaptateur matériel explicite, compilation DXC DXIL/SPIR-V et réflexion des bindings/groupes.
- Buffers scalaires uint32/int32/float32, constantes DWORD, dispatch fixe ou calculé à partir du numthreads réel.
- Original, oracle facultatif, validation de tous les tests, benchmark des seules variantes correctes et comparaison appariée à l’original.
- Graphe d’ascendance SQLite, intermédiaires, diagnostics de compilation/backend, interruptions et reprise.
- Export de source, dépendances, tests, DXIL ou SPIR-V, diff, preuves et graphe complet reprenable.
- CyToolsCore réel : SDK, jobs, annulation, délais, sessions, stockage, contrôles d’accès, MCP stdio ; parcours externe `prepare -> propose`.
- Connecteur HTTP compatible OpenAI optionnel, vérifié avec une réponse HTTP déterministe.
- Interface CyUI : projets de démonstration, édition HLSL, choix des tests/tolérances et paramètres de mesure, progression/arrêt, comparaison, sélection/export, options persistantes anglais/français.

## Vérification effectuée

Les tests automatisés couvrent le vrai SDK et le vrai protocole MCP sur les deux backends, les cas d’échec, l’export avant purge d’une tâche, les délais et l’arrêt des processus. Les tests GPU ne passent que sur un device matériel ; aucun backend simulé ne produit les mesures. Le shader incorrect est rejeté sans échantillons de benchmark. Des tests distincts vérifient également les buffers flottants et signés, les groupes incomplets après changement de numthreads, le mapping SPIR-V, la mémoire partagée, les resets successifs et le refus de contrats non pris en charge. Voir les JUnit `tests-vulkan-*.xml` et `tests-d3d12-regression.xml`.

Le worker Vulkan a aussi été exercé avec la couche Khronos officielle et sa validation de synchronisation. Cette vérification de l’API est distincte des mesures de performance sans layers ; l’environnement et les diagnostics sont conservés dans `data/reports/vulkan/api-validation.json`.

Le problème de lancement CyUI observé pendant le développement était un chargement des polices dans `post_init`, avant remplacement de l’atlas par HelloImGui. Il est corrigé par le callback `load_additional_fonts`. Les captures dans `data/reports/ui/` proviennent de l’application réellement exécutée, pas d’une maquette. Le lanceur natif et les cinq thèmes ont un contrôle de démarrage/fermeture automatisé ; voir les preuves générées.

Le nom commercial du pilote NVIDIA affiché par nvidia-smi et la version Windows DXGI sont deux représentations différentes ; les rapports utilisent la version DXGI capturée sur l’adaptateur exécutant le shader. Les indices et LUID sont ceux de la session Windows mesurée, pas des identifiants pérennes intermachines.

## Non validé ou prévu

| Élément | État |
|---|---|
| Intel D3D12/Vulkan | Chemins de code communs, matériel non testé ici |
| Windows ARM64 | Worker non compilé/validé |
| Snapdragon/Adreno, Quest | Worker Android/Vulkan et tests casque futurs |
| Vulkan Windows x64 NVIDIA / AMD intégré | Implémenté, tests matériels et preuves 0.2 séparées |
| Vulkan Linux / Android | Distribution/transport et qualification futurs |
| Textures, samplers, structures simples, buffers typés/bruts/CBV/vertex/index | Implémentés en 0.3, voir qualification support/ |
| Depth/stencil, blend, MRT/MSAA couleur | Implémentés en 0.4, voir data/reports/raster-states/ |
| Mesh/amplification | Replay ajouté en 0.5, voir data/reports/mesh/ |
| Tableaux à taille fixe, séquences compute, RayQuery compute | Implémentés en 0.6, voir data/reports/advanced/ |
| Alias, layouts complexes, bindless, lectures MSAA depth/stencil | Extensions encore nécessaires |
| Unreal | Contrat documenté, aucun plugin moteur livré |
| CyGPUInspector en jeu | Documentation de coopération et tests shaders locaux ; capture/scène non testée |
| Inférence LLM distante ou modèle local | Non exécutée ; aucun modèle téléchargé ; agent externe attendu via MCP/SDK |
| Preuve formelle d’équivalence et d’absence de race | Non fournie ; tests empiriques et contrôles de contrat |
| Horloges/puissance/température verrouillées | Non contrôlées ; conditions inconnues explicitement enregistrées |
| Test d’endurance sur plusieurs heures | Non effectué |

Les résultats de performance ne s’appliquent qu’au shader, aux tailles et aux configurations documentées. Un résultat bruité reste `valid_unstable`, même si sa médiane est inférieure. Un gain isolé ne démontre pas un gain global d’application.

La qualification 0.4 des états raster se trouve dans data/reports/raster-states/. Les anciennes preuves support/ restent les rapports de la version 0.3 avec leurs hashes originaux.

La qualification 0.5 mesh/amplification se trouve dans data/reports/mesh/. Les anciennes qualifications restent celles de leurs versions. Les pipelines ray tracing dédiés restent à implémenter ; mesh/task est ajouté en 0.5 pour les GPU exposant les fonctionnalités nécessaires.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Identité des binaires (0.7)

La comparaison porte sur le hash du shader sélectionné et ceux de toutes les étapes liées avec leurs noms d’entrée/profils. Une compilation strictement identique à la référence conserve les timings bruts, mais gain_fraction/speedup restent null et improved=false ; elle n’obtient pas le statut valid_improved ni une sélection automatique. Cela empêche une fluctuation de mesure de promouvoir le même programme compilé. Une différence binaire reste soumise aux contrôles de sorties, dispersion et comparaisons alternées existants.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.


## Passerelle Unreal 0.9

Le [plugin Unreal](UNREAL.md) ajoute le catalogue des familles et des compilations natives à la CLI, à CyToolsCore MCP/SDK et à CyUI. Une capture de compilateur ne constitue pas automatiquement un replay autonome. UE 5.5 est la première cible réelle ; le cook patché et les versions 5.6–5.8 restent à qualifier. Les preuves historiques 0.8 conservent leurs identités et ne sont pas réécrites.
