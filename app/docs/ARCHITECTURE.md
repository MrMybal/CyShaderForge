# Architecture 0.11


[Current user manual · English](../../Documentation/Documentation.html#/en/integration/architecture) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/integration/architecture)

## Couches

```text
Agent MCP / SDK Python / CLI / CyUI
              |
CyMCPSDK : registre, MCP, ressources et chat
              |
CyShaderForge : identité, sessions et jobs persistants
              |
Experiments : snapshots, graphe SQLite, contraintes, comparaisons, classement
              |
Backend Protocol : probe / environment / compile / execute
              |
D3D12Backend                         VulkanBackend
DXC DXIL + worker D3D12              DXC SPIR-V + worker Vulkan
DXGI matériel                       VkPhysicalDevice matériel
              \                       /
                GPU timestamps / readback
```

Python 3.11 exécute les opérations métier et valide leurs entrées et sorties. Le SDK C++20 fournit les transports, le registre MCP et le service Conversation en plus des workers GPU séparés. L’interface Python de CyUI évite un second modèle métier et utilise les mêmes jobs que les agents. Le lanceur Win32 démarre le Python privé sans console.

`cyshaderforge/backend.py` définit le protocole. Une compilation retourne un artefact opaque, son format, son hash, les commandes et sa durée. Une exécution retourne les sorties, dimensions réellement utilisées, identité matérielle et échantillons GPU. L’orchestrateur manipule des fichiers et du JSON ; il ne manipule aucun objet DirectX ou Vulkan. La fabrique sélectionne le backend du projet ou de l’expérience ; l’historique, la validation, les stratégies et les agents sont communs. Le contrat Vulkan et ses limites sont décrits dans [VULKAN.md](VULKAN.md).

Depuis 0.3, `resources.py` décrit les layouts et fixtures sans objets API ; `pipeline.py` décrit les étapes liées, les sorties observables et les artefacts de compilation. Les workers possèdent des gestionnaires de ressources communs au compute et au raster, avec des tables de descripteurs, images/samplers et transferts adaptés à chaque API. Le replay raster hors écran et le compute fournissent le même résultat à l’orchestrateur. Un changement de numthreads ne s’applique qu’au compute ; une recherche raster conserve les signatures et étapes liées.

`compile` compile des étapes supplémentaires sans inventer de validation ; `capabilities` expose les chemins implémentés et leurs limites séparément des features du device. La [matrice de couverture](SUPPORT_MATRIX.md) et le [format v2](PROJECT_FORMAT_V2.md) définissent la portée actuelle et les extensions restantes.

## Isolation et cycle de vie

`ProcessWorker` appartient à CyShaderForge et gère les processus enfants des jobs. Deux workers possédés exécutent la compilation et le dispatch ; un troisième est créé seulement pour le connecteur HTTP optionnel. Les sous-processus du compilateur sont arrêtés avec leur propriétaire. Les limites de réponse sont contrôlées côté parent ; le worker natif attend sa fence au plus 15 secondes. Un délai ou une annulation attend l’arrêt réel des processus avant de libérer les réservations.

Le Runtime sérialise les opérations, et déclare en plus le groupe d’exclusivité `gpu`. Les estimations RAM/disque prennent en compte les cas et les répétitions ; elles ne constituent pas une limite physique ou une mesure de VRAM. La coordination concerne un Runtime. Plusieurs services et les applications externes peuvent charger le même GPU : les conditions et la dispersion doivent être consultées.

L’exécution n’est pas un bac à sable de code GPU. Le contrat porte sur des shaders compute fournis ou générés pour le projet ; les tests de sorties ne démontrent pas l’absence universelle de course ou d’accès invalide. Une erreur de pilote/device removal produit un échec conservé, sans sélection automatique d’un périphérique logiciel.

## Persistance

Depuis 0.11, `unreal_validation.py` décrit des workloads explicites et recalcule leurs verdicts depuis les readbacks natifs ; `unreal_jobs.py` gère les inventaires et lots reprenables. Ils échangent uniquement des fichiers et JSON avec le plugin. Les validations s’ajoutent au journal de chaque variante et gardent le matériel/contexte de leur propre essai. Elles n’autorisent aucun cook ni gain implicite. Le format est documenté dans [UNREAL_WORKLOADS.md](UNREAL_WORKLOADS.md).

Depuis 0.10, `memory.py` conserve séparément les recettes de transformation et leurs preuves dans un catalogue JSON et des fichiers adressés par leur contenu d’identification. Les jobs CyMCPSDK enregistrent les propositions terminées, récupèrent les recettes adaptées dans `prepare` et offrent recherche/import/export JSONL. La mémoire ne dépend d’aucun type Unreal ou objet GPU. Les scores distinguent tentative, observation distincte, compilation, validation et gain mesuré ; voir [le contrat de mémoire](TRANSFORMATION_MEMORY.md).

Chaque expérience possède son propre `history.sqlite3`, un verrou d’écriture et des dossiers immuables par variante. Les chemins de bundle sont confinés ; les fichiers déclarés sont copiés dans le workspace privé du job. Les hashes de la source, des includes, des entrées, de DXC, de sa DLL, du worker et du cœur sont conservés.

Un nœud contient son parent, sa provenance, sa source, le diff, les diagnostics, les tests réellement passés et les échantillons. Une exécution interrompue reste un nœud `interrupted`, jamais un résultat correct. Les nœuds `valid_intermediate` restent sélectionnables pour préparer un gain ultérieur. Les performances sont toujours comparées à la référence originale ; l’ascendance indique la progression de la recherche.

Les exports utilisent la sauvegarde cohérente de SQLite et incluent le graphe complet. Le sous-dossier `project/` contient la source sélectionnée, tandis que `experiment/project/` conserve la source originale. La réouverture rebase les chemins d’artefacts vers le nouvel emplacement. Le rapport JSON externe utilise des références relatives. Les commandes historiques conservent les informations nécessaires au diagnostic ; pour reproduire, utiliser le projet portable et l’installation documentée.

## Statuts

| Statut | Sens |
|---|---|
| `baseline` | Original validé sur les tests et mesuré |
| `valid_improved` | Tests passés et critère de gain satisfait sur tous les benchmarks |
| `valid_intermediate` | Tests passés, gain cohérent non démontré |
| `valid_unstable` | Tests passés, dispersion excessive |
| `rejected_validation` | Écart de sortie ou contrainte de groupe de threads violée |
| `rejected_error` | Compilation, backend, contrat ou intégrité en échec |
| `timeout`, `cancelled`, `interrupted` | Essai incomplet, non exportable comme shader validé |

Un export manuel d’un intermédiaire ou d’une variante instable est possible, avec son statut conservé. Une variante rejetée ne peut être exportée comme résultat sélectionné.

Depuis 0.4, pipeline.py normalise le target historique vers targets lors de l’exécution. Les deux workers possèdent les mêmes états MRT/blend/depth-stencil/MSAA et exposent les mêmes sorties serrées. Les temps GPU excluent la résolution MSAA couleur, dont le temps mural est séparé. Aucun état natif ni type moteur ne traverse le contrat portable. Les lectures depth/stencil MSAA et les séquences mixtes compute/raster restent des extensions explicites.

Depuis 0.5, le pipeline graphique peut remplacer les étapes classiques par mesh et amplification. La compilation des étapes, le matériel, les fixtures, les comparaisons, l’historique et les exports conservent le même chemin. Seules la création du PSO/les capacités et la commande de lancement diffèrent : stream MS/AS D3D12 et DispatchMesh, ou EXT mesh/task Vulkan. Le payload Vulkan est contrôlé structurellement. Les décomptes de groupes API et tailles par étape sont enregistrés ; les timestamps nuls sont non comparables.

Le worker D3D12 lit le préfixe PSV0 documenté, en contrôlant tailles et type d’étape avant tout accès. Il refuse les payloads non liés ou de tailles différentes, et conserve les tailles dans les mesures. Le worker Vulkan compare les signatures de types des payloads et borne les allocations de sortie avec la granularité physique. Ces contrôles complètent la validation empirique et ne prouvent pas l’absence de race ni la validité de tous les indices dynamiques.

## Extensions 0.6

Le contrat v2 inclut désormais descriptor_array pour les tableaux à taille fixe, pipeline.type=compute_sequence pour les ressources GPU partagées entre passes compute, et acceleration_structure pour le replay RayQuery compute. La compilation, la sauvegarde, l’export et le transport MCP/SDK utilisent le cœur commun. Les détails, limites, exemples JSON et mesures par passe sont documentés dans [ADVANCED_REPLAY.md](ADVANCED_REPLAY.md). Les preuves reproductibles sont dans data/reports/advanced/VALIDATION.md. La version 0.7 ajoute les [pipelines ray tracing dédiés](RAY_PIPELINES.md) avec les six étapes, shader tables, triangles et AABB. Les séquences mixtes compute/raster et les connecteurs Unreal/Quest restent des extensions distinctes.

## Extension 0.8

Le [contrat des scènes ray tracing](RAY_SCENES.md) ajoute les indices uint16/uint32, les bibliothèques nommées, les tables multiples et les constantes locales par enregistrement. Le format simple 0.7 reste accepté. Les références de prise en charge limitée à un seul groupe dans les sections historiques décrivent cette ancienne forme ; la qualification 0.8 conserve les nouveaux essais séparément.


## Passerelle Unreal 0.9

Le [plugin Unreal](UNREAL.md) ajoute le catalogue des familles et des compilations natives à la CLI, à CyMCPSDK et à CyUI. Une capture de compilateur ne constitue pas automatiquement un replay autonome. UE 5.5 est la première cible réelle ; le cook patché et les versions 5.6–5.8 restent à qualifier. Les preuves historiques 0.8 conservent leurs identités et ne sont pas réécrites.
