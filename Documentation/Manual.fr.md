# Utiliser l’assistant, le CLI et MCP

## Un catalogue d’opérations commun {#operations}

L’interface, le CLI et les transports CyMCPSDK partagent 79 opérations, dont 16 commandes de l’application ouverte. Consultez les vrais schémas de paramètres au lieu de construire les arguments d’après les libellés :

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation desktop_run
& $py app/cysf.py invoke unreal_workloads
```

## Assistant intégré {#chat}

Dans **Assistant**, choisissez une API avec outils ou Ollama et configurez le modèle. Activez les modifications du message lorsque vous souhaitez des écritures. L’assistant peut changer d’onglet, ouvrir projets/expériences, modifier les brouillons, enregistrer une révision et lancer/afficher/annuler des tâches via les commandes de l’application.

Pour un éditeur Unreal ouvert, fournissez la configuration exportée par CyUEMCPSDK dans **Configuration MCP Unreal** ou par `--unreal-mcp-config`. Les outils de l’éditeur choisi apparaissent dans la catégorie `editor` (`editor_` avec le catalogue complet historique). Cette connexion est distincte des workers GPU autonomes et demande l’éditeur correspondant ouvert.

## Connecter un client MCP externe {#mcp}

Lancez `CyShaderForge.exe --mcp-port 8766`. Avec le profil **Free** par défaut, connectez-vous à `http://127.0.0.1:8766/mcp` sans jeton. Les opérations enregistrées sont disponibles sans confirmation supplémentaire. Le serveur écoute en loopback et valide les arguments dans chaque profil. `/.well-known/cymcp` publie les métadonnées de découverte, dont les exigences de jeton.

Pour imposer un jeton et les permissions de l’identité, définissez `CYSF_MCP_TOKEN` et lancez avec `--mcp-profile protected_access`. Les choix explicites sont sauvegardés par dossier de données. Les profils sont `free` (sans jeton ni restriction d’opérations), `local_controlled` (permissions d’opérations sans jeton), `token_only` (jeton sans restriction d’opérations) et `protected_access` (les deux). Consultez la configuration choisie avant connexion.

Le serveur stdio autonome démarre avec `runtime/python/Scripts/python.exe app/tool.py --data-dir data/mcp mcp`. Adaptez `app/mcp.example.json` aux chemins absolus de votre installation. Le CLI peut se connecter à une fenêtre ouverte par `--connect http://127.0.0.1:8766/v1`.

## Suivre le cycle de la tâche {#jobs}

MCP expose par défaut les cinq outils d’un gateway compact (six avec Code Mode optionnel). Commencez par `cy_tools_search({view:"categories"})` pour afficher les nombres de fonctions. Recherchez dans une catégorie, par exemple `{category:"functions",query:"scan"}`, puis chargez `functions.scan` avec `cy_tools_describe` et appelez-la via `cy_tools_call`. Chaque fonction reste découvrable, y compris les jobs asynchrones et les contrôles de tâches. Les catégories utilisent un point : `desktop.state`, `unreal.workloads`, `jobs.submit.run`, `jobs.get_job`, `tasks.finish_task`. Les noms CLI d’origine restent valides ; `CYSF_MCP_DEFERRED_TOOLS=0` restaure le catalogue MCP complet d’origine pour les anciens clients. Les CLI d’agents externes utilisent leur configuration MCP native.

Ajoutez `grep:{"text":"error","ignore_case":true,"limit":20,"context_lines":1}` à `cy_tools_call` pour filtrer les résultats dans le SDK natif. Poursuivez la lecture du résultat conservé avec `cy_resources_grep`, en recopiant `resource.uri`, les mêmes réglages et `cursor:nextCursor`, jusqu’à `complete:true`. Ne répétez jamais une opération pour lire une autre page. Les références expirent et appartiennent à leur appelant.

**Code Mode embarqué** dans l’Assistant est activé par défaut dans le build standard. `CYSF_MCP_CODE_MODE=0` ou sa case le désactive. L’assistant peut alors chaîner `await tools.call(...)` dans `cy_tools_execute` et renvoyer les champs finaux choisis. JavaScript s’exécute dans l’application sans Node.js ni shell. Les permissions et l’autorisation de modification du message s’appliquent à chaque outil. Sans Code Mode, utilisez des appels séparés.

L’index documentaire est activé par défaut via `cy_tools_search({view:"documentation"})` ; `CYSF_MCP_DOCUMENTATION=0` le désactive. La découverte charge uniquement les métadonnées. Lisez les entrées `readable:true` avec `cy_resources_read` ; les manuels complets anglais et français sont explicitement disponibles comme ressources textuelles. Les liens CyDoc et autres lecteurs demandent le lecteur du client. `CYSF_MCP_DOCUMENTATION_INDEX` sélectionne un index personnalisé ; les liens seuls ne téléchargent aucun document.

La séquence historique suivante demande `CYSF_MCP_DEFERRED_TOOLS=0`. Avec le gateway par défaut, appelez les noms à point correspondants via `cy_tools_call` après avoir chargé leurs schémas.

1. Appelez `op_run` avec projet/périphérique dans `parameters`.
2. Interrogez la tâche renvoyée avec `cy_get_job` jusqu’à un état final.
3. Appelez `op_prepare`, produisez le HLSL complet, puis soumettez `op_propose` avec parent et métadonnées de changement.
4. Attendez de nouveau ; examinez validation et mesures avant la branche suivante.
5. Exportez vers un dossier durable avant que `cy_finish_task` supprime les fichiers temporaires.

Le connecteur HTTP facultatif pour `optimize` utilise `CYSF_LLM_URL`, `CYSF_LLM_MODEL` et éventuellement `CYSF_LLM_API_KEY`. Il est distinct de MCP. Aucun fournisseur ou modèle n’est requis pour tester les candidats fournis ou utiliser les shaders exportés.


# Préparer et reprendre les campagnes de validation

## Suites de scènes de bureau {#desktop}

Une suite énumère des sélections compilées variante/scène/sonde. `unreal-scene-suite-create` fige expériences et bundles de scènes. `unreal-scene-suite-run` accepte moteur/hôte et `--max-items` ; inspectez et exportez avec les commandes correspondantes. Backend/adaptateur sont fixés à la création. **Scènes en lot** propose le même parcours. Les lignes terminées sont conservées ; lisez séparément réussites, rejets et indéterminations.

## Lignes de campagne Android {#android}

| `kind` | Entrées figées et rôles des processus |
| --- | --- |
| Scène Material (par défaut) | Un APK, carte/matériau, candidat/sonde, plan de caméras ; original/candidat/sonde/restauré |
| `global_compute` | Paire APK original/candidat pour `FCysfRuntimeProbeCS` ; sept tailles fixes et 64 gardes |
| `buffer_compute` | Un APK et UnrealBufferComputePlan ; original/candidat/restauré |
| `texture_compute` | Un APK et UnrealTextureComputePlan ; original/candidat/restauré |

Déclarez les lignes avec la bonne ABI. Les lignes compute refusent les options scène/sonde/XR/tolérance sans rapport. Les fichiers CLI/CyUI peuvent utiliser `scene_plan_file` ou `compute_plan_file`, relatifs à ce fichier. SDK/MCP fournit le plan inline résolu. La création fige des copies vérifiées et déduplique les APK par SHA256 ; les dossiers d’entrée originaux peuvent ensuite disparaître.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-campaign-create ROWS_JSON --destination NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-preview NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-run NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-inspect NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-export NEW_CAMPAIGN NEW_EXPORT
```

## Prévisualiser et reprendre {#resume}

L’aperçu vérifie les instantanés locaux et choisit les mêmes prochaines lignes que le runner. Il liste rôles, lectures, identités APK et besoins XR, sans ADB, compilation ni nouvelle tentative. `inputs_verified: true` est compatible avec `device_checked: false` ; ce n’est ni un test de disponibilité du casque ni une estimation de durée.

`--max-items` limite les nouvelles lignes. Les lignes `passed`, `rejected_outputs` et `inconclusive` restent terminées. Les lignes techniques `error` demandent `--retry-errors`. Une annulation laisse la ligne en attente avec une tentative conservée ; une ligne interrompue recommence toute sa séquence de rôles. Aucun résultat partiel n’est crédité comme validé. Des verrous empêchent les écritures concurrentes.

## Preuves conservées et export portable {#retained}

Une ligne n’importe une ancienne validation que si vous fournissez explicitement `validation_id` et que sa requête complète correspond. La preuve importée porte `origin: retained` et son horodatage original ; un nouvel essai appareil porte `origin: run`. Réutiliser une preuve n’est pas une mesure fraîche.

L’inspection revérifie identités et lectures sous-jacentes. L’export conserve APK, sauvegardes SQLite, preuves brutes et empreintes. Exportez avant le nettoyage MCP. La reprise d’un export vérifie et archive d’abord son ancien reçu d’empreintes ; exportez de nouveau après les essais. Les résultats restent séparés par matériel réel et configuration de rendu/entrée. Aucun statut de campagne ne transforme une preuve de conformité seule en gain de performances.


# Se repérer dans l’application

## Partir d’un projet enregistré {#project}

Lancez `CyShaderForge.exe`. Dans **Projet**, ouvrez un `project.cysf.json` ou choisissez un exemple. Détectez les GPU du backend et de la cible d’exécution sélectionnés. Modifiez les brouillons de source et de tests, puis utilisez **Enregistrer le shader et les tests** avant de lancer la référence. Modifier un brouillon seul ne change pas l’expérience enregistrée.

**Exécuter la référence** crée la base de comparaison. Utilisez **Variantes** pour consulter l’historique, comparer les sources, choisir un parent et exporter la sélection. Les vues de comparaison et de validation/mesures expliquent pourquoi une tentative est conservée ou rejetée.

## Choisir un panneau {#panels}

| Panneau | Utilisation |
| --- | --- |
| Projet / Variantes | Sources, réglages des tests, références, historique et export |
| Agent / MCP | Préparer le contexte et soumettre le HLSL complet d’un candidat |
| Assistant | Connexion à un modèle avec outils et conversation ; activer les modifications du message pour permettre les écritures |
| Prise en charge | Capacités réelles de compilation, exécution, validation et mesure du GPU sélectionné |
| Fonctions HLSL / Mémoire | Découverte locale des fonctions et preuves des transformations conservées |
| Unreal / Lots Unreal | Capture native, compilation, sélection de jobs et lots |
| Scènes en lot | Suites de validation en scènes reprenables |
| Quest / XR / Campagnes Quest | Essais Android cuits et campagnes préparées |
| Options | Langue, thème, taille du texte, configuration, licences et mises à jour installées |

Certains libellés de tâches conservent leur orthographe française dans l’interface actuelle. Le manuel utilise les mêmes identifiants d’opérations dans les deux langues.

## Tâches, préférences et aide {#jobs}

La zone de progression commune affiche la tâche active. **Arrêter** demande l’annulation du worker possédé ; attendez un état final avant de lancer un autre essai. Le **Journal** peut être copié pour le diagnostic. Une réponse de transport peut précéder la fin d’une tâche asynchrone.

Enregistrez préférences et configuration dans **Options**. Choisissez-y l’anglais ou le français. Utilisez **Aide** ou **F1** pour ouvrir le manuel local au sujet du panneau courant ; le dossier `Documentation` complet doit rester à côté de l’application. À l’ouverture, la langue du manuel suit celle de l’application.


# Explorer, reprendre et exporter les variantes

## Référence et branches {#history}

Une expérience fige sources, dépendances, tests et identité d’exécution. Gardez cette référence fixe. `prepare` assemble le contexte pour une stratégie ; `candidate` lit un fichier candidat complet, tandis que `propose` reçoit la proposition via l’interface d’opérations commune. Utilisez `--parent VARIANT_ID` pour explorer depuis une variante intermédiaire. L’historique conserve chaque parent, modification, décision de validation et mesure, y compris les tentatives infructueuses.

Choisissez les autorisations numériques du projet avant l’exécution. Changements de précision, approximations et changements de groupes doivent respecter les contraintes déclarées. Un contrôle textuel des tokens ne démontre pas l’équivalence mathématique ; les jeux d’entrée et validations spécialisées définissent la portée testée.

## Reprendre une expérience {#resume}

Ouvrez son dossier dans l’interface ou exécutez `inspect EXPERIMENT`. Continuez avec le même backend, le même périphérique et le contexte d’implémentation/compilateur conservé. Si les identités ou fichiers immuables diffèrent, créez une nouvelle expérience ou recapturez le contexte hôte au lieu de modifier les preuves sauvegardées. L’annulation conserve l’historique ; attendez l’arrêt du worker avant de reprendre.

## Exporter avant le nettoyage {#export}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

Source sélectionnée, includes, tests, mesures brutes, rapports et historique accompagnent le résultat. `checksums.json` vérifie l’intégrité du paquet. `integration-result.json` contient variante et parent, identités originale et proposée, chemins source/patch/rapport et métadonnées hôte.

Un patch est relatif au parent de la variante. Appliquer directement le dernier patch à l’original est incorrect pour une branche à plusieurs étapes. Un connecteur doit utiliser la source finale et le bon hash de base, montrer le diff, garder une sauvegarde et refuser les conflits. Consultez l’[intégration hôte](doc:integration#host).

Les workspaces de tâches MCP sont temporaires. Exportez vers un dossier durable **avant** `cy_finish_task`. Rouvrez cet export après nettoyage ; la fin d’un appel MCP ne signifie pas à elle seule la fin du job GPU.


# Découvrir et réutiliser les fonctions HLSL

## Découvrir sans exécuter {#discovery}

La découverte s’exécute sur CPU au chargement des projets enregistrés, à la préparation du contexte ou au traitement des variantes ; les scans explicites acceptent aussi fichiers HLSL, dossiers, manifestes de projet et captures Unreal vérifiées. Elle trouve définitions lexicales exactes, définitions renommées, fonctions similaires et appels statiques. La similarité aide à chercher ; elle ne prouve pas l’équivalence du comportement.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py functions-scan app/demo/functions/repeated.hlsl
& $py app/cysf.py functions-query --query Evaluate00
```

Les résultats comprennent occurrences, lignes, appelants et empreintes distinctes des dépendances/contexte compilateur. Les scans ne téléchargent pas d’includes et ne copient pas de moteur. Limites : 512 fichiers, 32 MiB au total et 2 MiB par source ; découpez explicitement les grands inventaires. `--function-index-dir` ou `CYSF_FUNCTION_INDEX_DIR` choisit l’index durable. La limite par défaut de la base est 32 MiB ; configurez explicitement `CYSF_FUNCTION_INDEX_MAX_MIB` si nécessaire.

## D’une fonction à un remplacement réutilisable {#reuse}

1. Utilisez `functions-plan` pour choisir une cible dans une capture vérifiée.
2. Créez un jeu d’essai avec `functions-fixture`, en déclarant domaines des paramètres et entrées déterministes. Les deux versions reçoivent les mêmes octets sauvegardés. Textures, ressources opaques et dérivées demandent un jeu compute ou pixel explicite.
3. Exécutez l’expérience référence/candidat habituelle. Préservez signature, dépendances et autorisations numériques.
4. Utilisez `functions-record` avec un `contract.input_domain` explicite. Le candidat doit être un enfant direct valide de l’original dont la seule modification lexicale est le corps de la fonction sélectionnée. Les sorties enregistrées sont revérifiées indépendamment.
5. Interrogez `functions-library` ; `functions-apply` écrit un nouveau candidat pour les correspondances exactes. Les correspondances renommées ou proches demandent une revue. Compilez et validez dans le contexte cible.

Les domaines utilisent `min`/`max`, une liste cyclique `values` ou des `bits` uint32 pour les flottants encodés. Définissez diviseurs valides et encodages des normales/textures. Les jeux d’essai acceptent 4096 lignes et 2 MiB de source/entrées ; la bibliothèque conservée est plafonnée à 32 MiB.

## Inspecter avant de mesurer {#spirv}

`spirv-inspect` compare du SPIR-V brut ou des conteneurs Unreal non compressés pris en charge, en vérifiant frontières des instructions et encadrement du payload. Il fournit taille, nombres d’instructions, branches et lectures de textures. Ce n’est ni un validateur sémantique ni une estimation de temps. Le compilateur peut intégrer ou supprimer des fonctions ; mesurez toujours le workload complet résultant. La réutilisation ne transfère aucun ancien score de gain et n’installe aucun override Unreal.


# Installer et mettre à jour

## Copie Windows installée {#installed}

Exécutez le setup hors ligne CyInstaller de confiance, choisissez une destination vide, puis lancez `CyShaderForge.exe`. L’installation Windows x64 par utilisateur comprend Python, CyUI, les workers natifs, la passerelle MCP et DXC. Un pilote GPU adapté reste nécessaire. Unreal et les outils Android sont des prérequis distincts pour leurs parcours respectifs.

Utilisez **Options → Rechercher des mises à jour** pour ouvrir CyInstaller. Le lancement avec `--check-updates` ouvre la même fenêtre. Le moteur local vérifie le dépôt GitHub configuré via HTTPS et les empreintes SHA-256 et permet de restaurer la version précédente. Cette release utilise explicitement `signing.mode: github` ; elle ne porte pas de signature de release Ed25519. Si son moteur ou son reçu manque, relancez le setup de confiance ou utilisez la procédure `repair --dir` du moteur pour une installation gérée encore identifiable.

## Choisir le dossier d’installation {#directory}

Le dossier personnel proposé est `%LOCALAPPDATA%\Programs\CyShaderForge`. Le dossier final, le raccourci du menu Démarrer et l’entrée de désinstallation Windows portent tous le nom **CyShaderForge**. Vous pouvez choisir un autre dossier vide, y compris sur un autre disque, si votre compte peut y écrire. Program Files n’est pas imposé ; une destination protégée peut nécessiter des permissions supplémentaires.

Changer le dossier par défaut ne déplace pas une installation existante. Continuez à mettre à jour une installation gérée par son propre moteur, à son emplacement enregistré. Pour déplacer une copie installée, fermez-la, sauvegardez ses dossiers AppData et projets externes hors des deux racines d’installation, désinstallez **sans supprimer configuration ni données**, puis lancez le setup de confiance dans le dossier vide souhaité. Démarrez la nouvelle copie et vérifiez réglages et projets avant de retirer la sauvegarde. Ne renommez pas le dossier d’un programme installé et ne modifiez ni reçus ni chemins de registre. Le déplacement d’une [copie portable entière](doc:installation#portable) suit son parcours distinct pris en charge.

Une première installation refuse une destination non vide avant les actions de nettoyage ancien. Si une ancienne installation occupe le dossier normal, préservez ses données et utilisez d’abord son désinstalleur vérifié ; confirmez que la cible est disponible avant le setup. N’ajoutez pas de suffixe d’installeur pour contourner un dossier occupé.

## Compiler les sources {#source}

Prérequis : Windows x64, Python 3.11+, Visual Studio 2022 avec le développement C++, CMake et un SDK Windows fournissant DXC. Les dépendances comprennent CyMCPSDK, CyUI et libcurl avec TLS ; préférez une libcurl x64 statique avec Schannel. Fournissez `-CurlRoot` si nécessaire.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File app/scripts/setup.ps1
.\CyShaderForge.exe
```

Le setup prépare un environnement Python local, les dépendances verrouillées et DXC SPIR-V vérifié par empreinte, compile les workers et le lanceur, génère les démonstrations et exécute les contrôles logiciels. Il n’installe aucun pilote GPU. Exécutez le setup séparément sur chaque machine.

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/build.ps1
& .\runtime\python\Scripts\python.exe app/tool.py sdk-version
```

La compilation privilégie un checkout CyMCPSDK voisin ; `-CyMCPSDKRoot` en sélectionne un autre. La révision de repli est la 0.8.0 (`721df76`), incluant son correctif de délais HTTP en parallèle. CyUI est verrouillé en 1.3.0. Les versions sont enregistrées dans `app/dependencies.lock.json` et `app/requirements.lock.txt`. Les workers Release sont dans `runtime/build/Release/`.

Le gateway JavaScript est compilé et activé par défaut. Désactivez-le avec `CYSF_MCP_CODE_MODE=0` ou la case de l’Assistant ; `app/scripts/build.ps1 -CodeMode:$false` exclut le module d’un build personnalisé. L’index documentaire est activé par défaut et charge les contenus uniquement sur lecture explicite ; `CYSF_MCP_DOCUMENTATION=0` désactive sa vue de découverte. `-Insight` compile l’instrumentation CyInsight facultative ; `CYSF_TRACE_FILE` sélectionne le fichier de capture de l’application. `-QuickJSSource` et `-CyInsightSource` sélectionnent les sources locales des dépendances. Les builds personnalisés sans Code Mode conservent le gateway ordinaire avec `CYSF_MCP_CODE_MODE=0`. `sdk-version` indique les capacités du binaire.

## Fichiers et récupération {#data}

| Type | Copie installée | Checkout source |
| --- | --- | --- |
| Préférences | `%APPDATA%\CyberAlien\CyShaderForge` | `data/settings` |
| Jobs, index, exemples, exports, journaux | `%LOCALAPPDATA%\CyberAlien\CyShaderForge` | `data` |
| Brouillons non enregistrés à la fermeture | `recovery` dans le dossier de données | `recovery` sous `data` |

Les projets ouverts ailleurs restent à leur emplacement. Pour migrer, fermez les deux copies, conservez une sauvegarde externe et installez dans un nouveau dossier vide. Comparez les réglages et données en conflit avant de les copier. Rouvrez les projets personnels à leur emplacement d’origine.

Le CLI installé utilise `runtime/python/python.exe app/cysf.py` ; celui du checkout utilise `runtime/python/Scripts/python.exe app/cysf.py`. Pour sélectionner un compilateur ou worker explicite, consultez la [configuration des backends](doc:pipelines#vulkan).

## Copie portable autonome {#portable}

[Téléchargez l’archive portable Windows x64 complète](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-portable.zip), extrayez tout et lancez `CyShaderForge.exe`. Gardez ensemble `_cyinstall/`, Python privé et le manuel complet. Le plus petit `*-portable-payload.zip` est une entrée de l’updater, pas l’archive utilisateur.

Les réglages sont dans `data/settings` ; projets, exemples, jobs, exports, cache et journaux restent sous `data/` de cette copie. CyInstaller préserve tout `data/` lors des mises à jour et retours arrière. Fermez l’application avant de déplacer son dossier entier. Une copie déplacée résout son reçu et ses données depuis sa nouvelle racine ; elle ne met à jour ni une installation ni un autre dossier portable.

Utilisez **Options → Rechercher des mises à jour** ou `CyInstallerUpdate.exe` dans ce dossier portable. Les fichiers sont préparés avant la demande de fermeture normale ; les brouillons non enregistrés sont conservés dans `data/recovery`. Le moteur local relance avec `--cy-updated-from` ; la confirmation de démarrage reste activée. Le retour arrière garde la version précédente du programme et conserve les données utilisateur.

## Accès GitHub et migration {#trust-migration}

Le dépôt de releases est privé. Les téléchargements manuels nécessitent votre accès GitHub ; les recherches/téléchargements non authentifiés du moteur ne peuvent pas récupérer ses assets privés. Aucun jeton de compte n’est inclus. Les mises à jour en ligne deviennent disponibles lorsque les assets du dépôt configuré sont accessibles sans authentification. Setup hors ligne et extraction portable restent possibles pour les utilisateurs autorisés. La distribution applicative est Windows x64 ; le runner Android n’est pas une application Linux.

Aucune release CyShaderForge antérieure n’avait été publiée dans ce dépôt au moment de cette transition. Les setups locaux 0.19.0 utilisaient Ed25519. Si vous en avez installé un, une mise à jour ordinaire vers le mode GitHub est volontairement refusée. Fermez l’ancienne application, sauvegardez configuration/données AppData et projets externes, désinstallez **sans nettoyage ni purge des données**, puis installez la version actuelle dans un nouveau dossier vide. L’identifiant permanent et les chemins AppData installés restent inchangés. Comparez les fichiers existants avant toute restauration. Ne modifiez pas les reçus, n’effacez pas les clés de confiance et ne contournez pas les signatures pour imposer une rétrogradation en place. Gardez le setup original pour récupération jusqu’à confirmation de la nouvelle installation.


# Intégrer une application hôte

## Frontière du cœur {#architecture}

Le cœur Python de CyShaderForge gère validation du projet, historique, durée de vie des workers et mémoire des transformations. Des workers D3D12/Vulkan isolés compilent/exécutent les workloads déclarés. CyUI, CLI et CyMCPSDK utilisent les mêmes handlers applicatifs. Les types moteur comme `FString`, `FShader`, UObject et objets RHI restent hors du cœur.

Explorez le graphe pour suivre chaque responsabilité. Sa vue textuelle énumère les mêmes nœuds et connexions ; les liens ouvrent les pages correspondantes du manuel.

```graph
{"id":"integration-flow","nodes":[{"id":"host","title":"Connecteur hôte","description":"Exporte sources, ressources et identité hôte ; fait revoir les changements durables.","x":0,"y":0,"outputs":[{"id":"bundle","label":"Bundle portable","type":"exec"}],"link":"doc:integration#host"},{"id":"core","title":"Cœur des expériences","description":"Vérifie les projets et conserve historique immuable et preuves.","x":340,"y":0,"inputs":[{"id":"bundle","label":"Entrée","type":"exec"}],"outputs":[{"id":"trial","label":"Essai","type":"exec"},{"id":"export","label":"Résultat choisi","type":"exec"}],"link":"doc:experiments#history"},{"id":"gpu","title":"Worker GPU isolé","description":"Compile, compare les sorties observables et mesure l’intervalle déclaré.","x":680,"y":0,"inputs":[{"id":"trial","label":"Requête","type":"exec"}],"link":"doc:results#timing"},{"id":"review","title":"Revue hôte","description":"Vérifie le workload hôte réel avant d’appliquer une modification source.","x":680,"y":260,"inputs":[{"id":"export","label":"Résultat","type":"exec"}],"link":"doc:unreal-scenes#validation"}],"links":[{"from":["host","bundle"],"to":["core","bundle"]},{"from":["core","trial"],"to":["gpu","trial"]},{"from":["core","export"],"to":["review","export"]}]}
```

## Contrats d’entrée et de sortie {#host}

Un connecteur produit un dossier projet v1/v2 valide et consomme un export. `HostConnector` décrit export du contexte, aperçu du changement, application revue et validation dans l’hôte. Matérialisez les includes virtuels en fichiers relatifs portables et préservez leur mapping hôte et SHA256 original. Rendez explicites définitions compilateur, ressources, bindings et états. La métadonnée opaque `integration.targetPlatform` n’active pas d’exécution distante.

Le reçu d’intégration reste v1. Avant application, vérifiez les empreintes hôte originales, montrez le diff et gardez sauvegarde/transaction. Des sources divergentes constituent un conflit. Utilisez variante finale et bonne base de patch pour un historique à branches. Une substitution compilée en mémoire n’est pas une application durable. Le [cook Unreal](doc:unreal-cook) fournit un parcours distinct d’override source audité.

## Coopérer avec un profileur {#profiler}

CyGPUInspector peut fournir dispatchs observés, ressources et contexte de mesure via son propre serveur MCP. Un shader décompilé est une reconstruction et doit garder cette provenance. Construisez des jeux d’entrée explicites, exécutez l’expérience CyShaderForge, puis mesurez de nouveau dans la scène hôte en conditions représentatives. Une capture n’est pas un mécanisme général de replay. Temps par commande, passe, noyau isolé et frame ne sont pas une même métrique. Aucun composant CyGPUInspector n’est incorporé à CyShaderForge.


# Utiliser la mémoire des transformations

## Recettes et observations {#recipes}

La mémoire locale conserve des recettes réutilisables et les preuves de leurs applications. Les opérations de candidat/proposition enregistrent automatiquement leurs résultats. Un objet `transformation` explicite fournit clé immuable, titre, stratégie, recette, préconditions et portée. Sans lui, une entrée `observed-*` garde la description fournie ou le patch exact ; l’application ne déduit pas que deux modifications constituent la même recette.

Réutilisez une clé seulement pour une définition strictement identique. Une nouvelle approximation, précondition ou opération demande une nouvelle clé. Les stratégies comprennent `loop_unroll`, `texture_fetch_reduction`, `branch_restructuring`, `uniform_specialization`, `precision_reduction`, `math_approximation` et `manual`. Réduire la précision demande une autorisation ; approximer demande une tolérance non nulle. Les préconditions restent à vérifier.

## Récupérer et consulter les preuves {#evidence}

`memory_record` peut importer une variante existante autre que l’original, y compris des résultats de délai/annulation conservés, si sources, entrées et artefacts immuables correspondent encore. Il ne répète pas d’essai GPU. Si l’écriture mémoire a échoué après un essai, l’historique de l’expérience reste disponible pour réessayer.

La mémoire conserve identités des sources/artefacts, configurations et résultats. Une validation hôte limitée à la conformité reste distincte d’un gain mesuré stable. Les configurations GPU/pilote/backend/scène différentes ne sont pas fusionnées en score universel. `prepare` et `unreal_prepare` fournissent aux agents des indices pertinents de taille bornée.

## Stockage et export {#storage}

Dans un checkout, le dossier par défaut est `data/transformation-memory` ; une copie installée utilise son dossier de données utilisateur. Remplacez-le par `CYSF_MEMORY_DIR`, `--memory-dir` ou `memory_dir` du SDK. Il reste hors des workspaces MCP temporaires. `memory.json` et les preuves référencées font autorité ; `memory.index.sqlite3` est un index dérivé reconstruisible. Des écritures concurrentes peuvent renvoyer `Busy` ; réessayez après la fin de l’autre écriture.

Utilisez les opérations mémoire exposées par `list-operations` et `describe-operation` pour rechercher et exporter un dataset. Aucun modèle entraîné n’est fourni et cette mémoire n’entraîne ni ne transmet de données par elle-même.


# Comprendre CyShaderForge

CyShaderForge aide les développeurs de shaders à tester sur de vrais GPU des transformations HLSL proposées avec une IA. Partez d’un shader et de ses ressources, définissez les sorties attendues et les contraintes, comparez les candidats, puis exportez le résultat choisi. Le shader exporté n’a besoin d’aucun modèle IA.

## Choisir un point de départ {#getting-started}

| Votre objectif | Point de départ |
| --- | --- |
| Essayer un exemple complet et réduit | [Première expérience](doc:quickstart) |
| Installer ou compiler l’application Windows | [Installation](doc:installation) |
| Utiliser l’interface de bureau | [Se repérer dans l’application](doc:desktop) |
| Tester un shader provenant d’Unreal | [Parcours Unreal](doc:unreal) |
| Exécuter sur Meta Quest | [Runner Android autonome](doc:quest) ou [Unreal Android](doc:unreal-android) |
| Comprendre un résultat inattendu | [Résolution de problèmes](doc:troubleshooting) |

## Ce que démontre une expérience {#scope}

La compilation, l’exécution, la conformité des sorties et une amélioration mesurée sont des résultats distincts. Réussir les cas déclarés établit la conformité pour ces cas. Les temps concernent le GPU, le pilote, le compilateur, le backend et les conditions enregistrés. Un shader isolé plus rapide demande encore une validation représentative dans son application hôte.

```diagram
{"type":"flow","title":"De la source à un résultat réutilisable","description":"Seuls les candidats dont les sorties sont acceptables passent à la comparaison des performances. L’application hôte constitue une étape de validation distincte.","nodes":[{"id":"project","label":"Source, ressources, cas de test","x":0,"y":0},{"id":"validate","label":"Compiler et comparer les sorties","x":260,"y":0},{"id":"measure","label":"Mesurer les candidats admissibles","x":520,"y":0},{"id":"export","label":"Exporter et valider dans l’hôte","x":780,"y":0}],"edges":[{"from":"project","to":"validate"},{"from":"validate","to":"measure"},{"from":"measure","to":"export"}]}
```

## Les objets utilisés {#concepts}

- **Projet :** sources, includes, ressources, jeux d’entrée, règles numériques et politique de mesure dans `project.cysf.json`.
- **Expérience :** un instantané immuable de la référence et un historique à branches des tentatives et de leurs preuves.
- **Variante :** une transformation proposée, reliée à son parent. Une variante rejetée reste utile dans l’historique.
- **Export :** un résultat portable sélectionné, ses rapports et une expérience reprenable. Exportez avant le nettoyage du workspace temporaire d’une tâche MCP.
- **Validation hôte :** un scénario Unreal ou d’une autre application vérifiant les ressources et passes qui utilisent réellement le shader.

Windows x64 est la cible de bureau. D3D12 et Vulkan ont des listes de périphériques et des contrôles de capacités distincts. Le runner Android ARM64 utilise Vulkan via ADB. Consultez les [pipelines pris en charge](doc:pipelines#support) avant de préparer un workload.

## Lire le manuel {#navigation}

Utilisez l’arbre pour la référence et les liens précédent/suivant pour un parcours d’apprentissage. Recherchez avec **Ctrl+K** ; les résultats peuvent ouvrir directement la section utile. Passez de l’anglais au français en conservant le sujet. **Mon espace** contient les favoris et les notes personnelles ; leur persistance dépend du stockage du navigateur. Les schémas s’agrandissent dans le lecteur et se ferment avec Échap. Les graphes défilent avec la page tant que vous n’activez pas **Explorer le graphe**.


# Choisir un backend et un pipeline

## La prise en charge comprend plusieurs capacités {#support}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices --backend vulkan
& $py app/cysf.py capabilities --backend vulkan --adapter 0
```

| Workload | Contrat d’exécution |
| --- | --- |
| Compute | Buffers/textures/constantes et dispatch déclarés |
| Vertex/pixel, geometry, hull/domain | Pipeline raster lié hors écran et états déclarés |
| Mesh/amplification | Mesh + pixel, amplification facultatif, groupes directs sur GPU compatible |
| RayQuery inline | Jeux d’entrée compute, structures d’accélération natives et capacités requises |
| Ray tracing dédié | Pipeline DXR/Vulkan, tables de shaders, triangles ou AABB procédurales |
| Shader Unreal | Capture/compilation native puis workload ou scène représentative distincte |

Les fonctions et formats du périphérique déterminent l’exécution possible. Aucun GPU logiciel n’est substitué silencieusement. La lecture MSAA profondeur/stencil, `SV_StencilRef`, les séquences mixtes compute/raster, l’indexation bindless/non uniforme et les scènes ray tracing dynamiques restent hors du contrat général documenté.

## Configurer D3D12 et Vulkan {#vulkan}

D3D12 utilise DXC depuis PATH ou le SDK Windows ; `CYSF_DXC` et `CYSF_WORKER` sélectionnent des chemins explicites. Vulkan utilise le loader système et le compilateur SPIR-V ; `CYSF_DXC_SPIRV` et `CYSF_VULKAN_WORKER` les remplacent. Comparez les variantes dans le même backend et le même contexte.

Les espaces de registres sont explicites. En v1 Vulkan, le set 0 associe `tN` à N, `uN` à 32+N et `b0` à 64. En v2, utilisez les espaces déclarés du projet et le contrat du schéma. La réflexion vérifie les layouts avant exécution. Temps de transfert hôte et portée de passe Vulkan restent identifiés séparément dans les résultats.

## Tableaux et compute multipasse {#advanced}

Les tableaux fixes de descripteurs demandent les entrées de chaque élément et une ABI cohérente. `descriptor_array` utilise une `size` déclarée et un `index` par ressource (2 à 32 éléments). Il n’active pas de ressources bindless non bornées.

`pipeline.type: compute_sequence` décrit 2 à 16 passes ordonnées partageant les allocations GPU. `selected_pass` désigne la seule source modifiable. Les sources des autres passes restent immuables. Les UAV sont réinitialisés avant la chaîne entière, pas entre les passes. Des barrières conservatrices rendent les écritures visibles. Comparez le temps total apparié ; les métriques par passe expliquent le comportement sans remplacer ce total.

## Ray tracing {#ray-tracing}

RayQuery inline et pipelines dédiés ont des contrats distincts. Les étapes dédiées comprennent raygeneration, miss, closesthit, anyhit, callable et intersection. Les scènes étendues acceptent triangles indexés uint16/uint32, bibliothèques nommées, enregistrements multiples et constantes locales uint32. Vérifiez bornes des indices, entrées uniques et références des tables avant exécution. Ces scènes statiques ont des ressources explicites ; un shader de jeu cuit demande toujours son contexte hôte.

Quest 3/Adreno 740 a exercé compute, des cas raster hors écran nommés et RayQuery inline. Son pilote qualifié n’expose ni mesh/amplification ni pipelines ray dédiés. Consultez la [préparation Android](doc:quest).


# Décrire un projet de shader portable

Un bundle est un dossier contenant `project.cysf.json` en UTF-8 et ses fichiers source/données. Les chemins sont relatifs à ce fichier. Partez d’une démonstration complète générée et modifiez une copie ; un shader seul ne fournit pas les données et états de pipeline nécessaires à son exécution.

## Champs communs aux projets {#fields}

| Champ | Contenu à fournir |
| --- | --- |
| `schemaVersion`, `name`, `backend` | Version acceptée, nom lisible, `d3d12` ou `vulkan` |
| `source` | Fichier principal, includes exhaustifs, entrée, profil, options autorisées et définitions |
| `resources` | Noms, types, bindings SRV/UAV/CBV, espaces et dispositions |
| `tests` | Entrées nommées, valeurs initiales, constantes, domaines de dispatch/draw et sorties indépendantes facultatives |
| `comparison` | Tolérances absolue/relative et politique des non-finis |
| `constraints` | Autorisations numériques, changements de groupes permis et restrictions de transformation |
| `benchmark` | Cas sélectionnés, échauffements, répétitions, appariement et politique de stabilité/acceptation |
| `integration` | Métadonnées opaques du producteur/hôte ; ce bloc n’exécute aucune commande |

## Projets compute existants : v1 {#v1}

La version 1 reste acceptée. Elle décrit jusqu’à 16 buffers structurés scalaires de quatre octets, `uint32`, `int32` ou `float32`, dans l’espace de registres 0. Au moins un UAV observable est nécessaire. Les constantes occupent jusqu’à 32 DWORDs en `b0, space0` ; fournissez le padding HLSL, par exemple `[Count, 0, 0, 0]`. Encodez les constantes flottantes par leurs bits IEEE754 uint32.

Chaque ressource demande exactement une source d’entrée : fichier, `values` inline ou `generator` fill/random. Les fichiers ont exactement la longueur déclarée. Les fichiers `expected` indépendants, s’ils existent, doivent couvrir tous les UAV. `groups` déclare des groupes fixes ; `elements` dérive les groupes du `numthreads` réfléchi. Ne spécifiez pas les deux. Sans ces champs, le domaine est `[count,1,1]`.

## Ressources étendues et graphisme : v2 {#v2}

Utilisez la v2 pour les buffers structurés/vectoriels/bruts/typés, textures et samplers, constant buffers explicites et pipelines graphiques. Les champs structurés demandent offsets et stride explicites ; le padding n’est pas comparé comme une valeur du shader. Lire une chaîne de mips et écrire un mip sélectionné correspondent à des vues différentes. Déclarez des formats et jeux d’entrée complets adaptés aux vues.

Les projets raster décrivent étapes liées, buffers de sommets/indices, topologie, instances et nombres de dessins. Les états comprennent une à huit cibles couleur, clear/blend/masques, profondeur/stencil et MSAA pris en charge. Seule la source sélectionnée change ; étapes liées et ressources restent dans le contexte immuable. Consultez les [pipelines](doc:pipelines) pour les tableaux de descripteurs, séquences et ray tracing.

## Vérifier avant l’exécution {#checks}

Les includes littéraux relatifs doivent être déclarés, noms et bindings doivent être uniques, et la réflexion doit correspondre aux layouts et groupes déclarés. Le périphérique peut imposer des limites plus strictes que le schéma. Conservez des cas limites comme les groupes partiels et tailles frontières. Fixez les tolérances d’après le contrat numérique, pas simplement pour faire passer un candidat fautif.


# Exécuter un shader autonome sur Quest

Le runner autonome exécute compute, raster hors écran et RayQuery inline pris en charge sous le shell Android. Il partage projets, validation, mémoire et exports avec les expériences de bureau. Il ne remplace aucun shader d’un autre jeu installé. Les essais APK Unreal cuits utilisent un [harnais distinct](doc:unreal-android).

## Préparer le worker {#build}

Exécutez d’abord le setup Windows. Installez platform-tools Android, un NDK, Ninja et CMake 3.24+. Compilez avec `powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1`. La découverte du SDK utilise `ANDROID_HOME`, `ANDROID_SDK_ROOT`, puis le dossier SDK local Windows. Le script n’installe pas de paquets SDK.

La sortie est `runtime/android-arm64/cysf-vulkan-worker`, ARM64/API 29+, avec reçu de build. `CYSF_ANDROID_WORKER` et `CYSF_ADB` sélectionnent des chemins explicites. Un reçu voisin doit correspondre au hash du worker choisi.

## Autoriser et connecter {#connect}

Activez mode développeur et débogage USB, connectez le casque et acceptez l’autorisation de débogage dedans. Vérifiez `adb devices`. La sélection automatique demande exactement un appareil autorisé ; sinon fournissez `--android-device SELECTOR`.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py devices --backend vulkan --execution-target android
& $py app/cysf.py capabilities --backend vulkan --execution-target android
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

**Résultat attendu :** l’identité du GPU Android apparaît, les cas référence/correct/incorrect sont évalués sur l’appareil et un export reprenable est produit. Un temps ADB n’est pas un temps GPU.

## Garder la cible d’exécution {#run}

Utilisez `app/demo/project.vulkan.cysf.json` avec `run` et gardez `--execution-target android` sur run/candidate/compile/optimise. Le projet choisit Vulkan ; l’opération choisit Android. Il n’existe pas de repli vers le bureau. Reprendre une expérience Android demande les mêmes identités périphérique/firmware/compilateur/worker.

Les rapports séparent timestamps GPU et temps muraux d’envoi/processus/récupération et conservent les identités Android/SoC/pilote/compilateur. Les relevés batterie/thermiques peuvent être absents ; la température batterie n’est pas celle du GPU. Horloges, puissance et charge XR ne sont pas contrôlées. Répétez dans des conditions représentatives avant d’interpréter un gain.

L’annulation arrête la passerelle possédée et tente de nettoyer son dossier d’essai unique. Une déconnexion peut empêcher le nettoyage immédiat ; le délai côté appareil borne un essai actif lorsqu’il est disponible. Les autres applications ne sont pas arrêtées. Pour les erreurs, consultez le [diagnostic ADB](doc:troubleshooting#adb).


# Réaliser une première expérience

**Objectif :** utiliser le stencil entier fourni pour parcourir une expérience complète sans fournisseur IA. Il faut un [checkout Windows préparé](doc:installation#source) et un GPU compatible. Exécutez les commandes depuis la racine du dépôt. Dans une copie installée, remplacez `runtime/python/Scripts/python.exe` par `runtime/python/python.exe` ; les scripts de démonstration de développement demandent le checkout source.

## Choisir le périphérique {#device}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
& $py app/cysf.py capabilities --backend d3d12 --adapter 0
```

Choisissez un indice dans la liste du backend réellement utilisé. Pour Vulkan, ajoutez `--backend vulkan` à la découverte des GPU et utilisez le projet Vulkan ci-dessous.

**Résultat attendu :** le rapport nomme votre GPU physique et distingue compilation, exécution, validation et mesure. Si la découverte échoue, commencez par le [diagnostic du périphérique](doc:troubleshooting#device).

## Exécuter la démonstration complète {#demo}

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend d3d12 -Adapter 0
# Autre possibilité, dans une expérience distincte :
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend vulkan -Adapter 0
```

Le script utilise un nouveau dossier de sortie. Il vérifie l’original contre des sorties CPU indépendantes, évalue le candidat dont la boucle est déroulée, rejette un candidat volontairement faux et exporte le candidat correct. Les neuf cas de conformité comprennent des groupes partiels, des entrées nulles, des débordements et des données aléatoires fixes.

**Résultat attendu :** la référence passe, le candidat correct est conservé et le candidat incorrect est rejeté. Le candidat correct peut être plus lent : la conformité ne promet aucun gain. Consultez les chemins affichés par la commande.

## Refaire les étapes manuellement {#steps}

```steps
{"items":[{"title":"Créer la référence","body":"Exécutez la première commande ci-dessous et copiez le chemin d’expérience renvoyé. Utilisez-le à chaque occurrence de `EXPERIMENT`.","result":"L’original possède des instantanés de source et d’entrées ainsi que des résultats de validation.","troubleshooting":"Si la référence échoue face à son oracle, corrigez les entrées, ressources ou erreurs du shader avant de proposer un candidat."},{"title":"Préparer et comparer","body":"Préparez le contexte, puis soumettez les deux candidats fournis. Conservez les identifiants renvoyés pour retrouver le bon candidat.","result":"Les deux tentatives apparaissent dans la même expérience avec des décisions distinctes.","troubleshooting":"Un candidat rejeté est un résultat attendu de cette démonstration. Lisez ses différences sans l’assimiler à une erreur de transport."},{"title":"Exporter le résultat choisi","body":"Inspectez, sélectionnez l’identifiant de la variante correcte et exportez vers un nouveau dossier durable.","result":"L’export contient le shader, le rapport, les empreintes et l’expérience reprenable.","troubleshooting":"Choisissez une destination inutilisée et exportez avant de nettoyer une tâche MCP."}]}
```

```powershell
& $py app/cysf.py run app/demo/project.cysf.json --adapter 0 --conditions 'Machine au repos ; horloges non verrouillées'
& $py app/cysf.py prepare EXPERIMENT --strategy loop_unroll
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/unrolled.hlsl --adapter 0
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/incorrect.hlsl --adapter 0
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

Pour Vulkan, partez de `app/demo/project.vulkan.cysf.json`. `EXPERIMENT`, `VARIANT_ID` et `NEW_EXPORT_DIRECTORY` sont des valeurs de votre exécution, pas des fichiers d’exemple littéraux. Lisez les [résultats](doc:results) avant de choisir la transformation à conserver.


# Interpréter les validations et les temps

## Lire d’abord la décision {#decisions}

| Observation | Signification | Étape suivante |
| --- | --- | --- |
| Compilation réussie | Le compilateur accepte ce contexte | Vérifier l’exécution et les sorties |
| Sorties différentes | Les valeurs observables déclarées diffèrent | Examiner indices et écarts maximaux ; corriger le candidat |
| Candidat correct mais plus lent | Conforme sur les cas, sans gain | Le garder comme intermédiaire si utile |
| Temps instable/non comparable | Les preuves ne permettent pas un gain chiffré | Vérifier conditions et résolution des timestamps, puis répéter |
| Scène `passed` | Les cas hôte déclarés passent | Conserver la portée exacte scène/ressources/matériel |
| Scène `inconclusive` | Référence instable ou sonde invisible, par exemple | Corriger le scénario avant de juger le candidat |
| Campagne `finished` | Chaque ligne possède une décision finale | Lire séparément les nombres de réussites, rejets et indéterminations |

## Comparaisons numériques {#numeric}

Les sorties entières sont exactes. Les flottants suivent :

```text
abs(actual - reference) <= absolute_tolerance + relative_tolerance * abs(reference)
```

Le projet déclare aussi le traitement des non-finis. `reject` refuse les paires NaN/Inf ; `same` accepte deux NaN ou deux infinis de même signe. Consultez le nombre de différences, les écarts maximaux et les premiers indices fautifs. Si des sorties attendues indépendantes existent, l’original doit aussi les passer. Comparer à l’original seul ne suffit pas s’il est lui-même faux.

## Comprendre l’intervalle mesuré {#timing}

Les benchmarks autonomes conservent timestamps GPU, échauffements, échantillons bruts répétés, médianes, dispersion et ordre apparié original/candidat. Compilation, initialisation et transferts sont séparés. Les transferts utilisent le temps mural hôte, pas le temps GPU. Les sorties sont réinitialisées entre les essais. Les totaux multipasses comprennent les barrières de la chaîne ; les intervalles par passe ne doivent pas être additionnés pour reconstruire le total.

Le stencil utilise quatre paires alternées sur deux tailles, 10 échauffements et 31 échantillons par exécution mesurée. Pour les autres workloads, lisez la politique du projet sauvegardé. Les intervalles nuls ou non résolus donnent un résultat non comparable et des gains `null` ; `null` ne signifie pas 0 %.

## Conserver la portée avec le résultat {#scope}

Les parcours D3D12/Vulkan de bureau ont été exercés sur NVIDIA et AMD intégré. Les captures/compilations du plugin UE 5.5–5.8 n’établissent pas la même couverture de scènes/cook sur chaque version. Les scènes UE 5.5.4 nommées et les cas Quest 3/Adreno 740 sont des preuves plus ciblées. D’autres GPU, firmwares, permutations, scènes et versions hôte demandent leurs propres tests.

Les métriques statiques SPIR-V décrivent les instructions et la structure binaire ; elles ne prédisent pas le temps d’exécution. Des binaires identiques ne justifient pas une optimisation. La validation de scènes Android cuites conserve `benchmarked: false` et aucun gain de performances. Les temps de frame XR, intervalles SceneCapture et dispatchs isolés ont des portées différentes. Utilisez des essais hôte représentatifs avant toute conclusion au niveau du jeu.


# Résoudre un résultat inattendu

## GPU ou backend indisponible {#device}

**Vérifier :** lancez `devices` et `capabilities` avec les mêmes backend, adaptateur et cible que l’essai. Les indices D3D12 et Vulkan peuvent différer. Vérifiez pilote, chemin DXC, worker choisi et fonctionnalités du shader.

**Corriger :** choisissez l’indice renvoyé du périphérique physique et un jeu d’essai compatible. Pour Vulkan, vérifiez compilateur SPIR-V et loader système. Une compilation réussie ne remplace pas une capacité d’exécution absente.

**Réussite :** les capacités identifient le bon appareil et activent la voie nécessaire. Consultez la [configuration des backends](doc:pipelines#vulkan).

## Échec de compilation ou de chargement {#compile}

**Vérifier :** lisez l’erreur exacte de compilateur/schéma/réflexion. Contrôlez includes, chemins relatifs, entrée/profil, définitions, bindings, stride et padding des constantes. Unreal demande aussi l’identité du build moteur/compilateur capturé.

**Corriger :** modifiez le projet source ou le candidat et relancez. Recapturez après changement d’identité moteur/plugin. Créez une nouvelle expérience après changement incompatible d’implémentation.

**Réussite :** projet et artefact passent les précontrôles sans altérer les anciennes preuves. Continuez par la validation des sorties.

## Sorties différentes ou référence en échec {#outputs}

**Vérifier :** consultez premiers indices différents, écart maximal, entrées, fichiers attendus indépendants, dispatch et réinitialisations. Les résultats entiers doivent être exacts.

**Corriger :** réparez données/layout/logique. Si l’original échoue face à son oracle, corrigez d’abord l’expérience de référence. N’augmentez une tolérance flottante que si les exigences numériques le justifient.

**Réussite :** référence et candidat voulu passent tous les cas ; le contrôle volontairement faux échoue toujours.

## Aucun gain ou temps instables {#timing}

**Vérifier :** lisez échantillons bruts, dispersion, ordre apparié, résolution des timestamps, horloges/charge et intervalle mesuré. Un intervalle très court peut être non comparable. Vérifiez si les binaires diffèrent.

**Corriger :** utilisez des workloads plus grands représentatifs, des conditions stables et une nouvelle exécution si approprié. Gardez un intermédiaire correct plus lent si utile.

**Réussite :** une série stable et comparable étaye la décision affichée. Ne convertissez jamais un gain inconnu en 0 %, ni un temps mural en temps GPU.

## Validation de scène indéterminée {#scene}

**Vérifier :** références répétées/restaurées, sonde visible, cadrage, shader résident choisi, identités assets/configuration et temps déclarés.

**Corriger :** corrigez plan/sonde et recapturez les dépendances modifiées. Pour l’UI, utilisez le profil SImage ; pour HDR/temps mobile, exigez les acquittements natifs.

**Réussite :** des références stables et une sonde visible permettent de juger le candidat. Une campagne terminée seule ne suffit pas.

## Quest absent ou délai dépassé {#adb}

**Vérifier :** `adb devices`, autorisation dans le casque, appareils multiples, hash du worker ARM64 et chemins SDK. XR demande présence et focus actif. Lisez séparément journaux de transfert et de worker.

**Corriger :** autorisez l’appareil, fournissez son sélecteur, recompilez un worker/APK incompatible ou accordez un délai justifié pour transfert/démarrage à froid. Gardez la tentative échouée ; réessayez explicitement les erreurs de campagne.

**Réussite :** le périphérique physique demandé acquitte worker, APK et plan exacts. Un aperçu local avec `device_checked: false` ne le confirme pas.

## MCP a répondu mais le résultat manque {#mcp}

**Vérifier :** interrogez `cy_get_job` ; consultez état final et expérience sauvegardée. Vérifiez si le nettoyage de tâche a supprimé un dossier temporaire.

**Corriger :** attendez la fin, exportez vers un chemin durable avant `cy_finish_task` et rouvrez l’export. Résolvez `Busy` après la fin de l’autre écriture.

**Réussite :** fichiers conservés, empreintes et historique restent consultables après le nettoyage de session.

## Aide vide ou notes personnelles perdues {#reader}

**Vérifier :** gardez ensemble `Documentation.html`, `DocAI.md` et tout `DocData`. Ouvrez le HTML, pas `manifest.json`. Vérifiez que le fragment nomme une vraie page/ancre. Les politiques du navigateur pour les fichiers locaux peuvent limiter le stockage personnel.

**Corriger :** restaurez tout le dossier exporté, effacez les filtres de recherche si un sujet est masqué et choisissez la bonne langue. Utilisez un navigateur autorisant scripts et stockage locaux pour les notes. Aucun serveur ni accès réseau n’est nécessaire.

**Réussite :** arbre, recherche, changement anglais/français, schémas et vue texte du graphe fonctionnent depuis le HTML local. Les notes persistent seulement si le navigateur autorise le stockage à cet emplacement.


# Valider les shaders Unreal cuits sur Android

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


# Appliquer un override source validé

## Exigence de moteur source {#source-engine}

Un moteur installé peut capturer, compiler et exécuter les validations éditeur prises en charge. L’interception automatique et la substitution au cook demandent l’extension RenderCore fournie, **compilée dans un moteur source privé**. Le plugin refuse l’installation si elle manque. Installer le plugin ne peut pas activer des hooks absents du binaire moteur.

Générez le patch avec `integrations/unreal/generate_engine_patch.py`, examinez/appliquez-le dans la copie privée du moteur, puis recompilez éditeur, ShaderCompileWorker et hôte à la même révision. Le générateur vérifie les ancres sources 5.5–5.8 et ne modifie aucun moteur installé. Les identités Build.version et RenderCore lient captures et overrides ; recapturez/revalidez après changement de build.

Sous UE 5.5, `r.ShaderCompiler.JobCache=1` est nécessaire pour que le prétraitement passe par le hook. Le plugin refuse les opérations dépendantes si ce prétraitement est indisponible. UE 5.6–5.8 prétraitent avant soumission au worker et ne demandent pas cette protection du cache.

## Préparer, installer et annuler {#overrides}

1. Capturez le job exact du cook et compilez le candidat dans ce contexte.
2. Validez la variante sélectionnée par son workload hôte représentatif. Gardez l’identifiant de validation et les preuves de sonde si nécessaires.
3. Utilisez `unreal-stage EXPERIMENT VARIANT NEW_PACKAGE --validation-id VALIDATION_ID` pour préparer un paquet à examiner.
4. Examinez source finale et identités. `unreal-override-install PACKAGE --engine ENGINE --host-project UPROJECT` installe un override durable du projet avec reçu de transaction.
5. `unreal-override-rollback --host-project UPROJECT --transaction TRANSACTION_ID` restaure l’état précédent de cette transaction.

Un override est indexé par source/contexte/permutation exacts, pas par remplacement textuel général. La substitution d’un binaire résident en mémoire est un mécanisme distinct et n’installe pas de modification source durable.

## Auditer le cook {#cook}

Utilisez `unreal-cook MAP --engine ENGINE --host-project UPROJECT --capture-filter FILTER --destination NEW_DIRECTORY`. Un filtre précis borne les captures sans réduire la portée du cook demandé. Android utilise `--target-platform Android_ASTC` et la configuration mobile du projet.

Conservez journaux, captures, événements d’audit et empreintes des sorties. Vérifiez l’application réelle du contexte voulu. Des compteurs absents restent inconnus (`null`), distincts de zéro. Un dépassement de délai garde journaux et reçu de délai, pas de reçu de cook réussi. Les modifications `validation_only` restent limitées à la validation même si un cook les exerce.

Le parcours Global compute nommé sous UE 5.5 source comprend un recook audité et le shader sélectionné dans un jeu packagé sur NVIDIA/AMD. Le chemin Mesh Material BasePass pixel comprend scènes et recook audité ; il ne fournit pas de preuve en jeu packagé pour des matériaux arbitraires. Validez indépendamment le workload hôte final.


# Choisir un profil de validation Material

## Profils contrôlés {#profiles}

Les adaptateurs raster/Material contrôlés exécutent les artefacts compilés sélectionnés avec ressources déclarées et valeurs attendues indépendantes. Ils servent à une expérience numérique bornée. Ils ne reproduisent pas des Mesh Materials, éclairages ou états de scène arbitraires. Utilisez le [parcours en scènes](doc:unreal-scenes) pour une contribution représentative à l’image.

## Entrées scalaires et vectorielles {#parameters}

`material_parameters_fixture` capture le Material émissif linéaire contrôlé avec plusieurs cas d’entrée scalaires/vectoriels nommés. Fournissez `--material-inputs-file` pour personnaliser son contrat public. Gardez source/contexte exacts, dépendances et règles numériques avec chaque essai ; modifier le plan d’entrée change la portée.

## Texture2D et sélection des mips {#textures}

| Profil | Comportement déclaré |
| --- | --- |
| Point | Texture2D half linéaire, filtre point, mip 0, wrap/clamp |
| Bilinéaire | Grille UV et mip entier explicite |
| Trilinéaire | Grille UV et LOD fractionnaire explicite |

Choisissez `material_texture_fixture`, `material_mips_fixture` ou `material_trilinear_fixture` dans `unreal-capture`, avec `--material-texture-inputs-file` si nécessaire. Les profils gardent des identités distinctes. Octets natifs, sampler, format et dimensions sont vérifiés ; la vérification indépendante des lectures applique l’oracle du profil capturé. Un LOD explicite ne qualifie ni dérivées implicites ni textures de scène arbitraires.

## Tableaux de textures {#arrays}

`material_array_fixture` utilise `controlled_material_array_v1` : `UTexture2DArray` RGBA16F linéaire, filtre point, mip 0 et couche entière explicite. Les cas font varier tableau, couche, UV et gain. `layer` doit rester dans les bornes. La suite fournie a huit entrées sur cinq tailles. Les autres filtres/mips et couches fractionnaires demandent un autre contrat.

## Évaluation différentielle du Material généré {#differential}

`app/scripts/prepare_unreal_material_replay.py` convertit une capture pixel native vérifiée en projet portable v2. Il garde `CalcPixelMaterialInputs` et ses helpers et fournit aux versions originale/candidate les mêmes entrées stockées. Inspectez le layout SPIR-V avant exécution, puis utilisez les opérations run/propose/inspect/export habituelles sur la cible GPU souhaitée.

Cet adaptateur cible le layout UE 5.5 non-Substrate. Il compare les attributs Material générés, pas toute la base pass native, l’éclairage, le skinning, les textures de scène, le MSAA ou le multiview. Même réussis, ces tests demandent compilation native, vérification ABI et validation hôte avant un override durable.


# Valider un shader dans une scène Unreal

## Préparer des entrées représentatives {#prepare}

Enregistrez carte et assets. Capturez un bundle de scène avec un plan explicite : carte, matériau ou shader choisi, caméras, résolution et réglages de rendu. Le bundle conserve dépendances récursives, configuration, identités des modules natifs et shader résident. Tout changement demande une nouvelle capture. Pour un projet existant, travaillez dans une copie privée distincte.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-scene-capture SCENE_PLAN_JSON --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0 --destination NEW_SCENE
& $py app/cysf.py unreal-scene-validate EXPERIMENT --variant CANDIDATE_ID --probe-variant PROBE_ID --scene NEW_SCENE --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0
```

Remplacez les majuscules par les vrais chemins/identifiants de la capture native et de l’expérience compilée. **Résultat attendu :** images par vue, requêtes d’essai, identités natives et bilan revérifié indépendamment.

## Pourquoi une sonde est nécessaire {#validation}

Le replay compare les originaux répétés, le candidat, une sonde de contribution visible distincte et l’original restauré. Un candidat identique n’est significatif que si la référence est stable et que la sonde démontre l’effet du shader sélectionné sur les vues déclarées.

```diagram
{"type":"flow","title":"Décider pour une scène","description":"Vérifier la stabilité de la référence et la contribution du shader avant de juger les images du candidat.","nodes":[{"id":"original","label":"Répéter l’original","x":0,"y":0},{"id":"candidate","label":"Afficher le candidat","x":230,"y":0},{"id":"probe","label":"Afficher une sonde distincte","x":460,"y":0},{"id":"restore","label":"Restaurer l’original","x":690,"y":0}],"edges":[{"from":"original","to":"candidate"},{"from":"candidate","to":"probe"},{"from":"probe","to":"restore"}]}
```

Une référence instable ou une sonde invisible donne `inconclusive`. Un candidat exercé sur référence stable mais produisant des sorties fausses donne `rejected_outputs`. `passed` couvre seulement les cas déclarés et le contexte exact ; il ne prouve pas de gain en jeu et n’autorise pas le cook.

## Étendre prudemment le workload {#providers}

Les essais UE 5.5.4/D3D12 nommés couvrent Global vertex/pixel, Mesh Material vertex/pixel, matériaux éclairés et post-process sur les GPU qualifiés. Les autres vertex factories, Niagara, OCIO, Compute Framework et shader maps spécialisées demandent des fournisseurs de replay avec ressources et passes représentatives. Le hook compilateur commun capture largement le contexte, mais chaque voie d’exécution demande son scénario.

Pour des lignes explicites répétées, utilisez les [suites de scènes reprenables](doc:campaigns#desktop). Pour les matériaux UI, utilisez la [validation Slate](doc:unreal-ui) plutôt qu’un plan de caméras du monde.


# Tester les matériaux UI dans un projet privé

## Préparer une copie {#project}

Utilisez un projet enregistré et son moteur correspondant. Le script copie les entrées, préserve les octets de configuration et enregistre les empreintes. Il ajoute le connecteur et, pour un projet uniquement Blueprint, un petit module hôte. Les destinations existantes et chemins de recherche externes de plugins sont refusés ; intégrez d’abord les plugins requis dans un projet privé.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealEngine/UE_5.5'
& $py integrations/unreal/prepare_project.py --project C:/Projects/MyGame/MyGame.uproject --engine $engine --destination data/my-game-trial
./integrations/unreal/build.ps1 -Engine $engine -HostProject data/my-game-trial/MyGame.uproject
```

## Déclarer les cas UI {#cases}

Partez de `examples/unreal/ui-material-scene-plan.v1.json`. `rendering.capture_source: ui_material` dessine un Material UI comme `SImage` Slate via `FWidgetRenderer`. Chaque cas déclare identifiant, largeur, hauteur et teinte RGBA dans [0,1]. Pour figer le temps de jeu, fournissez `time_seconds` dans [0,3600] sur tous les cas ; les mélanges avec/sans temps sont rejetés. Transformations/FOV de caméras et flags du renderer du monde ne font pas partie de ce profil.

## Isoler le Material {#material-only}

`examples/unreal/ui-material-only-plan.v1.json` impose une `map` vide et `rendering.material_only: true`. Il charge seulement le Material cible et ses dépendances, sans compiler les matériaux sans rapport de la carte cible. Il démarre toujours le vrai RHI éditeur et le renderer Slate. Le reçu doit confirmer `material_only: true` et `target_map_loaded: false`. Un moteur froid peut encore passer du temps à compiler les shaders globaux.

Capturez avec `unreal-scene-capture`, sélectionnez les jobs réels avec `unreal-jobs`, puis suivez la [validation en scènes](doc:unreal-scenes#validation). Les types exercés sont `TSlateMaterialShaderPSDefault` et `TSlateMaterialShaderVSfalse` non instancié ; vérifiez l’inventaire réel. Les dépendances obligatoires manquantes font échouer la capture. Les références facultatives absentes sont enregistrées et leur apparition ultérieure demande une recapture.

**Résultat attendu :** cas SImage déclarés stables, sonde visible, bon candidat accepté et mauvais rejeté. Les essais UE 5.5.4 nommés couvrent D3D12 et Vulkan SM5/SM6 sur RTX 3090 et AMD intégré. Ils ne reproduisent ni widgets complets, ni comportement temps réel non contrôlé, ni shaders UI instanciés, ni UI mobile.


# Démarrer une expérience de shader Unreal

Le plugin et la passerelle facultatifs gardent les types moteur hors du cœur autonome. Une capture compilateur préserve famille, étape, permutation, vertex factory, pipeline et identité exacte du build moteur/compilateur. Elle ne constitue pas automatiquement un replay GPU portable.

## Préparer l’hôte et capturer {#capture}

Utilisez votre installation Unreal sous licence et l’hôte fourni ou une copie privée du projet. Compilez le plugin avec le moteur correspondant :

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$py = './runtime/python/Scripts/python.exe'
$ue = 'C:/UnrealEngine/UE_5.5'
$hostProject = (Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
& $py app/cysf.py unreal-capture catalog --engine $ue --host-project $hostProject --destination data/ue-catalog
& $py app/cysf.py unreal-capture global --shader-type FCysfSmokeCS --engine $ue --host-project $hostProject --destination data/ue-job
& $py app/cysf.py unreal-import data/ue-job --destination data/ue-experiment
& $py app/cysf.py unreal-prepare data/ue-experiment --strategy redundant_math
```

**Résultat attendu :** une capture native et une expérience avec son contexte exact. Soumettez le HLSL prétraité complet avec `unreal-propose ... --engine ... --host-project ...` ; inspectez avec `unreal-inspect` et exportez avec `unreal-export`. La compilation native seule n’établit pas la conformité des sorties.

## Choisir explicitement la cible {#targets}

La capture Global à cible explicite utilise un RHI nul et un format déclaré, indépendamment du GPU de l’éditeur. Les valeurs par défaut sont `PCD3D_SM6` ou Vulkan SM5/SM6 ; `--shader-format` prend la priorité, y compris pour Android. Vérifiez l’applicabilité de la permutation et les modules compilateurs disponibles. Un format listé ne prouve pas que le GPU ou SDK puisse l’exécuter.

Compilation/chargement du plugin et capture/compilation Global ont été exercés sous UE 5.5, 5.6, 5.7 et 5.8. Les qualifications scènes/cook restent attachées aux versions moteur nommées. Recapturez après changement d’identité de build.

## Choisir un workload adapté {#workloads}

Utilisez `unreal_workloads` pour découvrir les adaptateurs de validation. Les jeux compute/raster/Material contrôlés exercent des ABI déclarées. La [validation en scènes](doc:unreal-scenes) vérifie des shaders résidents sélectionnés ; [Slate UI](doc:unreal-ui) a son propre profil. Lots de compilation natifs et suites de scènes conservent des sélections explicites de jobs/variantes ; ils ne déduisent pas la couverture de scène d’un catalogue.

## Examiner les assets Material {#assets}

L’inventaire décrit cartes, matériaux des composants Mesh et blendables de post-process. Sélectionnez un vrai job natif avec type/étape/permutation/vertex factory. La présence dans l’inventaire ne prouve pas une contribution à l’image. L’évaluation du Material généré peut commencer par un [replay différentiel](doc:unreal-materials#differential), puis demande une validation hôte native. L’application durable suit le parcours distinct de [cook avec moteur source](doc:unreal-cook).
