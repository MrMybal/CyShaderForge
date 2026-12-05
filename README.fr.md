<table width="100%">
  <tr>
    <td width="300" align="left" valign="top">
      <a href="Documentation/Documentation.html#/fr/overview">Manuel utilisateur</a><br>
      <a href="https://github.com/MrMybal/CyShaderForge">Dépôt des sources</a><br><br>
      <a href="README.md">English</a> · <a href="README.fr.md">Français</a>
    </td>
    <td width="400" align="center" valign="middle"><strong>CyShaderForge</strong></td>
    <td width="300" align="right" valign="top">
      <a href="LICENSE"><strong>GPL-3.0-only</strong></a><br>
      <a href="CHANGELOG.md"><strong>0.21.0</strong></a><br>
      Windows x64 · D3D12 / Vulkan
    </td>
  </tr>
</table>

# CyShaderForge

**Expériences de shaders HLSL assistées par IA, avec validation GPU réelle, mesures reproductibles et intégration Unreal Engine.**

Partez d’un shader existant, de ses ressources et exigences de conformité. Compilez les transformations proposées, comparez leurs sorties, mesurez les candidats admissibles et exportez le résultat choisi. Chaque tentative reste dans une expérience reprenable, y compris les candidats rejetés et les intermédiaires utiles. Les shaders exportés fonctionnent sans modèle IA.

La version **0.21.0** utilise **CyUI 1.3.0** pour l’interface et **CyMCPSDK 0.8.0** pour le catalogue d’opérations, l’assistant et MCP. Consultez les [notes de version](CHANGELOG.md) et [limites de prise en charge](Documentation/Documentation.html#/fr/pipelines/support) pour la portée réelle.

Ouvrez localement [Documentation/Documentation.html](Documentation/Documentation.html#/fr/overview) après téléchargement/extraction du dépôt ou installation. Gardez tout `DocData/` à côté. Le lecteur CyDoc **0.2.0** fournit des éditions anglaise/française complètes, recherche, arbre, schémas et graphe interactif d’architecture sans serveur. L’aperçu de fichier GitHub n’exécute pas ce lecteur.

## Fonctionnalités

- Exécuter sur le matériel réel les workloads compute, graphiques et ray tracing pris en charge.
- Déclarer buffers, textures, samplers, constantes, dispatchs/draws, entrées, tolérances et transformations permises dans un projet versionné.
- Rejeter les sorties incorrectes avant comparaison des performances ; conserver échantillons bruts, erreurs et raisons des décisions.
- Créer des branches depuis les variantes intermédiaires, comparer les sources et exporter avec historique reprenable.
- Découvrir les fonctions HLSL répétées, renommées et similaires et conserver remplacements revus et recettes par configuration.
- Utiliser interface, CLI, SDK, assistant intégré ou clients MCP externes. Aucun modèle entraîné n’est fourni.

Commencez par la [première expérience](Documentation/Documentation.html#/fr/quickstart), puis lisez [validations et temps](Documentation/Documentation.html#/fr/results). Compiler, produire des sorties correctes et mesurer une amélioration sont des résultats distincts. Un shader isolé ne démontre pas un gain à l’échelle du jeu.

## Unreal Engine

L’intégration facultative comprend plugin éditeur, passerelle compilateur, captures natives, validation en scènes, overrides sources durables avec retour arrière et harnais privé de qualification cuite. Les types moteur restent hors du cœur autonome.

Compilation/chargement du plugin et capture/compilation Global natives ont été exercés sous **UE 5.5–5.8**. Des scénarios de bureau **UE 5.5.4** nommés couvrent Global et Mesh Material vertex/pixel, matériaux éclairés/post-process et UI Slate. Les essais Slate incluent D3D12 et Vulkan SM5/SM6 sur RTX 3090 et AMD intégré. Ils ne qualifient pas toutes les scènes ni toutes les versions moteur.

Le chemin Global compute sur moteur source comprend vrai cook, substitution auditée et shader sélectionné en jeu packagé ; le chemin Mesh Material comprend scènes et recook audité. La substitution au cook exige l’**extension RenderCore compilée dans un moteur source**. Les moteurs installés permettent les captures/compilations/replays éditeur documentés ; les autres fournisseurs de shader maps, vertex factories et scènes demandent leur qualification.

Un **runner Vulkan Android ARM64** exécute les jeux d’essai autonomes compatibles sur Quest autorisé par ADB. Un **harnais Unreal Android/OpenXR** distinct vérifie des scénarios Global, buffers/textures déclarés et Material cuits sur Quest 3. Plans caméra/HDR/temporels et campagnes mixtes reprenables gardent entrées et identités exactes. Les validations mobiles de conformité seule n’accordent ni gain mesuré ni autorisation de cook de production.

- [Démarrer avec Unreal](Documentation/Documentation.html#/fr/unreal)
- [Validation en scènes et UI Slate](Documentation/Documentation.html#/fr/unreal-scenes)
- [Profils Material](Documentation/Documentation.html#/fr/unreal-materials)
- [Overrides sources et cook](Documentation/Documentation.html#/fr/unreal-cook)
- [Quest autonome](Documentation/Documentation.html#/fr/quest) et [Unreal Android](Documentation/Documentation.html#/fr/unreal-android)
- [Suites et campagnes](Documentation/Documentation.html#/fr/campaigns)

---

## Compiler sous Windows

Pour une copie installée, utilisez le setup hors ligne CyInstaller de confiance et une destination vide. **Options → Rechercher des mises à jour** ouvre le moteur installé. La page [installation, données et récupération](Documentation/Documentation.html#/fr/installation) explique les organisations installée et checkout.

Le dossier proposé est `%LOCALAPPDATA%\Programs\CyShaderForge` ; un autre dossier ou disque accessible en écriture peut être choisi. Le raccourci et l’entrée de désinstallation portent le nom du produit. Les installations existantes restent à leur emplacement enregistré. Suivez la procédure de [choix du dossier et déplacement pris en charge](Documentation/Documentation.html#/fr/installation/directory) pour déplacer une copie installée en conservant ses données.

Pour compiler les sources : Windows x64, Python 3.11+, Visual Studio 2022 avec outils C++, CMake, SDK Windows avec DXC et pilote GPU adapté. CyMCPSDK, CyUI et libcurl avec TLS sont des dépendances de build ; une libcurl x64 statique Schannel est préférable.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File app/scripts/setup.ps1
.\CyShaderForge.exe
```

Le setup prépare Python local, dépendances verrouillées, DXC SPIR-V vérifié par empreinte, workers et démonstrations. Exécutez-le sur chaque machine. Recompilez avec `app/scripts/build.ps1`. Le build privilégie un checkout CyMCPSDK voisin ; utilisez `-CyMCPSDKRoot` ou `-CurlRoot` pour des chemins explicites. La révision SDK de repli est `721df76`. Les versions sont dans [dependencies.lock.json](app/dependencies.lock.json) et [requirements.lock.txt](app/requirements.lock.txt). Code Mode est compilé et activé par défaut ; `-CodeMode:$false` et `CYSF_MCP_CODE_MODE=0` le désactivent ; `-Insight` active les traces partagées de l’application.

## Exécuter une démonstration complète

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend d3d12 -Adapter 0
# Vulkan utilise sa propre liste de périphériques :
& $py app/cysf.py devices --backend vulkan
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend vulkan -Adapter 0
```

Utilisez un indice renvoyé par ce backend. La démonstration vérifie l’original contre un oracle CPU indépendant, accepte une variante correcte à boucle déroulée, rejette une variante fausse et exporte le résultat correct vers un nouveau dossier. Une variante correcte peut n’avoir aucun gain. Le [tutoriel détaillé](Documentation/Documentation.html#/fr/quickstart/steps) montre aussi les commandes manuelles. Le CLI installé utilise `runtime/python/python.exe` ; les commandes source utilisent `runtime/python/Scripts/python.exe`.

Pour Android, compilez avec `app/scripts/build-android.ps1` et lancez `app/scripts/demo-quest.ps1` après autorisation ADB. Le [guide Quest](Documentation/Documentation.html#/fr/quest) présente SDK/NDK et cibles d’exécution.

## Assistant intégré et MCP

L’[exemple SDK Python](app/scripts/sdk_example.py) montre le cycle des tâches applicatives sans fournisseur de modèle.

Le catalogue commun comprend **79 opérations**, dont **16 commandes de l’interface ouverte**. L’onglet Assistant accepte une API avec outils ou Ollama ; activez les modifications du message pour permettre les écritures. Il peut ouvrir projets/expériences, modifier et enregistrer les brouillons, changer d’onglet et contrôler les tâches. Fournissez une configuration éditeur CyUEMCPSDK pour utiliser Unreal ouvert dans la catégorie `editor` (`editor_` avec le catalogue complet historique).

```powershell
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation desktop_run
& $py app/tool.py sdk-version
```

Lancez `CyShaderForge.exe --mcp-port 8766` et connectez-vous à `http://127.0.0.1:8766/mcp`. Le profil `free` par défaut ne demande ni jeton ni confirmation supplémentaire. Les métadonnées de découverte sont à `/.well-known/cymcp`. Pour jeton et permissions d’identité, utilisez `CYSF_MCP_TOKEN` avec `--mcp-profile protected_access`. [Profils de connexion et cycle des tâches](Documentation/Documentation.html#/fr/assistant) explique les quatre profils et stdio.

MCP démarre avec un gateway compact : `cy_tools_search({view:"categories"})` liste catégories et nombres de fonctions, puis `cy_tools_describe` charge un schéma choisi. `cy_tools_call` appelle notamment `functions.scan` et `jobs.submit.run` ; attendez avec `jobs.get_job` et exportez les sorties utiles avant `tasks.finish_task`. Le `grep` natif filtre les résultats conservés avec contexte et pagination, sans répéter les commandes. `cy_tools_execute` et la découverte documentaire à la demande sont activés par défaut. `CYSF_MCP_CODE_MODE=0` et `CYSF_MCP_DOCUMENTATION=0` les désactivent séparément. `CYSF_MCP_DEFERRED_TOOLS=0` restaure les noms MCP d’origine pour les anciens clients. Adaptez [mcp.example.json](app/mcp.example.json) aux chemins absolus et consultez les [options et exemples d’intégration](app/docs/CYMCP.md). Le connecteur facultatif d’`optimize` utilise `CYSF_LLM_URL`, `CYSF_LLM_MODEL` et éventuellement `CYSF_LLM_API_KEY` ; MCP n’en dépend pas.

## Conformité et mesures

Les entiers sont comparés exactement. Les flottants suivent `abs(actual-reference) <= absolute_tolerance + relative_tolerance*abs(reference)`, avec politique des non-finis déclarée. Les tests définissent le domaine d’entrée vérifié.

Les temps autonomes conservent timestamps GPU, échauffements, données brutes, médianes, dispersion et paires alternées. Compilation, initialisation et transferts hôte restent séparés. Les intervalles non comparables gardent des gains `null`. Matériel, pilote, compilateur, backend et conditions restent attachés à chaque résultat. [Interprétez les résultats](Documentation/Documentation.html#/fr/results) avant de conclure sur les performances.

## Tests et qualification

Consultez [pipelines et limites](Documentation/Documentation.html#/fr/pipelines/support) et la [référence de qualification existante](app/docs/UNREAL_VALIDATION.md) pour les scénarios nommés. Autres GPU, systèmes, versions moteur, permutations et scènes mobiles demandent une qualification distincte. Les références techniques détaillées et procédures de développement reproductibles restent sous `app/docs/` ; les sections historiques décrivent leur version d’origine.

## Structure du projet et documentation

| Chemin | Rôle |
| --- | --- |
| `app/cyshaderforge/` | Cœur, schémas, historique, mémoire et opérations communes |
| `app/native/` | Workers D3D12/Vulkan isolés et lanceur |
| `app/desktop.py` | Interface CyUI ; Aide/F1 ouvre le sujet courant du manuel |
| `app/demo/`, `examples/` | Jeux d’entrée déterministes et exemples d’intégration |
| `integrations/unreal/` | Plugins, générateur d’extension moteur privée et harnais |
| `app/scripts/`, `app/tests/` | Outils de compilation et qualification |
| `Documentation/` | Lecteur hors ligne complet à distribuer |
| `.CyDocBuild/` | Sources/outillage documentaire, exclus du paquet applicatif |

La [résolution de problèmes](Documentation/Documentation.html#/fr/troubleshooting) part des symptômes, vérifications et résultats de récupération attendus. Les éditions anglaise et française partagent identifiants et ancres explicites stables. Les chemins et titres des anciennes références Markdown restent valides.

---

## Dépendances et licence

CyShaderForge est sous [GPL-3.0-only](LICENSE), copyright 2026 Cyberalien. Les composants tiers conservent leurs licences. Ce tableau est un index ; gardez les [notices complètes](LICENCES/SOURCES.md).

| Bibliothèque · source | Licence · texte | Utilisation / périmètre |
| --- | --- | --- |
| [CyMCPSDK](https://github.com/MrMybal/CyMCPSDK) | [MIT et notices des composants](LICENCES/CyMCPSDK/THIRD_PARTY_NOTICES.md) | Registre, MCP et assistant ; comprend les notices libcurl |
| [CyUI](https://github.com/MrMybal/CyUI) | [MIT / notices livrées](LICENCES/SOURCES.md) | Interface ; JetBrains Mono est sous SIL OFL 1.1 |
| [CyInstaller](https://github.com/MrMybal/CyInstaller) | [MIT / notices livrées](LICENCES/SOURCES.md) | Installation personnelle et mises à jour |
| [DXC](https://github.com/microsoft/DirectXShaderCompiler) | [Notices Microsoft/LLVM](LICENCES/SOURCES.md) | Compilation des shaders |
| [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers) / [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect) | [Conditions Apache-2.0/MIT par fichier / Apache-2.0](LICENCES/SOURCES.md) | Déclarations natives et réflexion |
| [nlohmann/json](https://github.com/nlohmann/json) | [MIT](LICENCES/SOURCES.md) | JSON natif |
| Python et paquets Python | [PSF et notices des paquets](LICENCES/SOURCES.md) | Runtime livré ; imgui-bundle comprend Dear ImGui et d’autres composants |
| [CyDoc 0.2.0](https://github.com/MrMybal/CyDoc/tree/9837f815cdaa67e3206f68e15d04f4700f040dbf) | [MIT](Documentation/DocData/notices/CyDoc-MIT.txt) | Lecteur documentaire hors ligne ; Node.js sert seulement à sa génération |

Unreal Engine est fourni séparément sous la licence Epic applicable. Aucun checkout ni moteur complet n’est inclus. [CyGPUInspector](https://github.com/MrMybal/CyGPUInspector) a été évalué séparément ; aucun code ni binaire n’est incorporé.

<details>
<summary>Références techniques détaillées</summary>

- [CYINSTALLER.md](app/docs/CYINSTALLER.md)
- [QUEST.md](app/docs/QUEST.md)
- [UNREAL_ANDROID.md](app/docs/UNREAL_ANDROID.md)
- [HLSL_FUNCTION_INDEX.md](app/docs/HLSL_FUNCTION_INDEX.md)
- [SUPPORT_MATRIX.md](app/docs/SUPPORT_MATRIX.md)
- [UNREAL.md](app/docs/UNREAL.md)
- [UNREAL_SCENES.md](app/docs/UNREAL_SCENES.md)
- [UNREAL_UI_MATERIALS.md](app/docs/UNREAL_UI_MATERIALS.md)
- [UNREAL_SCENE_SUITES.md](app/docs/UNREAL_SCENE_SUITES.md)
- [UNREAL_COOK.md](app/docs/UNREAL_COOK.md)
- [UNREAL_ASSET_AUDIT.md](app/docs/UNREAL_ASSET_AUDIT.md)
- [UNREAL_MATERIAL_DIFFERENTIAL.md](app/docs/UNREAL_MATERIAL_DIFFERENTIAL.md)
- [UNREAL_SOURCE_BUILD.md](app/docs/UNREAL_SOURCE_BUILD.md)
- [UNREAL_ANDROID_MATERIAL.md](app/docs/UNREAL_ANDROID_MATERIAL.md)
- [UNREAL_ANDROID_SCENARIOS.md](app/docs/UNREAL_ANDROID_SCENARIOS.md)
- [UNREAL_ANDROID_POST_PROCESS.md](app/docs/UNREAL_ANDROID_POST_PROCESS.md)
- [CYMCP.md](app/docs/CYMCP.md)
- [TRANSFORMATION_MEMORY.md](app/docs/TRANSFORMATION_MEMORY.md)
- [UNREAL_SCENE_SUITES.md#executed-qualification](app/docs/UNREAL_SCENE_SUITES.md#executed-qualification)
- [QUEST.md#reproduce-the-qualification](app/docs/QUEST.md#reproduce-the-qualification)
- [examples/unreal/android-post-process-tonemapper-plan.v1.json](examples/unreal/android-post-process-tonemapper-plan.v1.json)
- [UNREAL_ANDROID_TEMPORAL.md](app/docs/UNREAL_ANDROID_TEMPORAL.md)
- [UNREAL_ANDROID_CAMPAIGNS.md](app/docs/UNREAL_ANDROID_CAMPAIGNS.md)
- [UNREAL_ANDROID_BUFFERS.md](app/docs/UNREAL_ANDROID_BUFFERS.md)
- [UNREAL_ANDROID_TEXTURES.md](app/docs/UNREAL_ANDROID_TEXTURES.md)
- [ARCHITECTURE.md](app/docs/ARCHITECTURE.md)
- [PROJECT_FORMAT.md](app/docs/PROJECT_FORMAT.md)
- [PROJECT_FORMAT_V2.md](app/docs/PROJECT_FORMAT_V2.md)
- [VULKAN.md](app/docs/VULKAN.md)
- [INTEGRATION.md](app/docs/INTEGRATION.md)

</details>

## Téléchargements Windows

- [Installateur hors ligne](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-setup.exe)
- [Archive portable complète](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-portable.zip)
- [Fichiers de la release](https://github.com/MrMybal/CyShaderForge/releases/tag/v0.21.0)

Le dépôt est privé : les téléchargements manuels nécessitent un accès GitHub. Les recherches/téléchargements automatiques demandent des assets accessibles sans authentification ; aucun jeton GitHub n’est embarqué. Cette release utilise le dépôt configuré, HTTPS et SHA-256, sans signature cryptographique de release. Une installation Ed25519 refuse une rétrogradation ordinaire vers ce mode ; suivez les [instructions de migration](Documentation/Documentation.html#/fr/installation/trust-migration). Les copies portables utilisent leur propre moteur `_cyinstall/` et conservent `data/`, dont `data/settings`.
