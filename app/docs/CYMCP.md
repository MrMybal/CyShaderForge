# CyMCPSDK dans CyShaderForge


[Current user manual · English](../../Documentation/Documentation.html#/en/assistant/mcp) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/assistant/mcp)

Le même catalogue de 79 opérations est accessible depuis l’assistant, le terminal et MCP. Il couvre la découverte HLSL, les expériences D3D12/Vulkan, la mémoire de transformations, Unreal et Quest, avec 16 commandes pour la fenêtre ouverte. Les schémas métier sont dans [operations.json](../cyshaderforge/operations.json) et les commandes de fenêtre dans [desktop_actions.py](../cyshaderforge/desktop_actions.py). Le pont projette les schémas sur le profil du SDK 0.7.5. Le runtime vérifie aussi les contraintes complètes, notamment les expressions régulières et les multiples numériques.

## Construire

Dans le dépôt, exécuter `app/scripts/setup.ps1` ou `app/scripts/build.ps1`. CMake privilégie le checkout source voisin `../CyMCPSDK`. Utiliser `-CyMCPSDKRoot` pour indiquer un autre checkout local. En l’absence du checkout, CMake récupère CyMCPSDK 0.7.5 au commit `35d2d4f`, épinglé dans [dependencies.lock.json](../dependencies.lock.json). La couche HTTP du SDK utilise libcurl avec TLS. Sur Windows, utiliser de préférence un build x64 statique avec Schannel. Si CMake ne trouve pas libcurl, indiquer le dossier d’installation avec `-CurlRoot`.

Le pont Windows se trouve dans `runtime/build/Release/cysf-cymcp.dll`. La cible lie **Core**, **Platform**, **Http**, **MCP** et **AI**. La compilation exclut Local, ChatUI, Chat Lab et les exemples. CyUI utilise l’instance ImGui Python de l’application. Le panneau **Assistant** appelle le service Conversation à travers le pont natif. Le plugin Unreal continue à recevoir des tâches du runtime via son commandlet et ses interfaces d’export et d’audit existantes.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/tool.py sdk-version
```

## Terminal

```powershell
& $py app/cysf.py --help
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation functions_scan
& $py app/cysf.py invoke unreal_workloads
& $py app/cysf.py invoke functions_query --params-file .\query.json
```

`query.json` peut contenir `{"query":"Filter","limit":10}`. Les anciennes commandes métier de `cysf` et les sous-commandes de `app/tool.py` restent disponibles. `cysf invoke` produit le résultat JSON métier, un diagnostic JSON sur stderr en cas d’échec, et les codes 0 ou 1. Une erreur de syntaxe de commande retourne 2. `app/tool.py invoke` conserve l’enveloppe du job, notamment `jobId`, `state`, `outputs` et `error`. En mode local le CLI démarre son runtime sans interface.

Si la fenêtre possède déjà le répertoire des jobs, utiliser `--connect http://127.0.0.1:<port>/v1` avant la sous-commande. `invoke workspace_context` retourne le projet et les expériences sélectionnés dans la fenêtre connectée. Les fichiers opérationnels utilisent les chemins accessibles à l’instance qui exécute le job. Pour une connexion, utiliser des chemins absolus dans les arguments JSON. Les processus Unreal et GPU s’exécutent dans leurs workers ou commandlets existants.

## MCP externe

| Mode | Lancement | Transport et identité |
| --- | --- | --- |
| Serveur lancé par le client | `python app/tool.py --data-dir data/mcp mcp` | MCP stdio. Le client lance le processus sous le compte Windows. Configurer les chemins absolus de [mcp.example.json](../mcp.example.json). |
| Service sans interface | `python app/tool.py --data-dir data/mcp serve --port 8766` | MCP Streamable HTTP sur `http://127.0.0.1:8766/mcp`. Le CLI utilise `/v1`. Le profil par défaut est Free. |
| Fenêtre ouverte | `CyShaderForge.exe --mcp-port 8766` | Mêmes URL et transport. Le port 0 choisit un port libre. **Agent / MCP** affiche l’adresse. |

Le serveur HTTP écoute uniquement sur `127.0.0.1`. Sans choix de profil, il utilise **Free**, même si un ancien jeton est configuré. En Free, tout processus local qui connaît l’adresse peut appeler les opérations sous l’identité locale de l’application, sans jeton ni confirmation supplémentaire. Les schémas d’arguments et les validations métier s’appliquent aux quatre profils.

Quand le serveur est actif, `GET /.well-known/cymcp` renvoie le nom `CyShaderForge`, la même version que l’initialisation MCP, le chemin `/mcp` et le champ `requiresToken`. L’annonce publique est accessible sans jeton dans chaque profil et se limite à ces métadonnées et à l’identifiant de protocole `mcp`. Les opérations passent par `/mcp` ou `/v1` selon le client. CyMCPHub effectue le scan des ports et vérifie l’annonce avec `probe_local_mcp`.

| Profil | Option `--mcp-profile` | Connexion HTTP | Autorisations |
| --- | --- | --- | --- |
| Free | `free` | Adresse seule | Toutes les opérations |
| Local contrôlé | `local_controlled` | Adresse seule | Droits de l’identité sélectionnée |
| Jeton seul | `token_only` | Jeton Bearer | Toutes les opérations |
| Protégé | `protected_access` | Jeton Bearer | Droits de l’identité sélectionnée |

Un choix explicite par `--mcp-profile` est mémorisé par répertoire de données. Au lancement, cette option prime sur `CYSF_MCP_PROFILE`, puis sur le choix mémorisé et sur une préférence de bureau existante. Pour un profil à jeton, configurer `CYSF_MCP_TOKEN` avec un jeton aléatoire d’au moins 32 caractères dans l’environnement du service. Le client HTTP envoie `Authorization: Bearer <jeton>`. Le terminal connecté lit la même variable si elle est définie.

Dans les profils contrôlés, `CYSF_MCP_CLIENT_TOKEN` peut sélectionner une identité applicative distincte. `CYSF_CLIENT_TOKEN` sélectionne l’identité du service sans interface, des clients stdio et du CLI local. Les scripts existants peuvent fournir leur jeton via `CYTOOLS_TOKEN`. Le profil HTTP s’applique aux clients du listener. Le chat intégré conserve son autorisation d’écriture par message.

`app/tool.py --data-dir <dossier> create-client --name Lecteur --permission read-only` crée une identité de lecture limitée pour les profils contrôlés et le CLI local. Créer l’identité avant d’ouvrir une instance qui possède ce dossier. Les jobs et leurs espaces de travail restent privés à leur propriétaire, sauf partage explicite du job. Les droits de lecture ou d’écriture s’appliquent aussi aux commandes historiques et aux appels par le catalogue compact.

Le client peut utiliser les opérations synchrones avec des arguments directs, par exemple `functions_query`. Les alias `op_*` acceptent `{"parameters": {...}}` et rendent un job asynchrone. `cy_describe_operation` renvoie le schéma source complet. `cy_get_job`, `cy_cancel_job`, `cy_export_job` et `cy_finish_task` conservent les parcours existants. Pour un résultat à garder après la fin d’une tâche temporaire, exporter son bundle explicitement. Les jobs directs et les jobs CLI persistants survivent au redémarrage dans le répertoire choisi. Un job interrompu est enregistré comme tel à la réouverture. Les anciens jetons applicatifs, enregistrements SQLite, expériences et jobs sont relus dans leurs formats existants. Les clients limités à stdio peuvent aussi lancer `app/tool.py --connect http://127.0.0.1:8766/v1 mcp` pour joindre une instance existante.

## Assistant intégré

Dans l’onglet **Assistant**, choisir Ollama, OpenAI Responses, Anthropic Messages ou OpenRouter. Sélectionner **Connecter / restaurer**. Avec le champ **Modèle** vide, le SDK interroge le catalogue réel du fournisseur et sélectionne un modèle disponible. Ollama utilise l’instance locale sans clé par défaut. Les autres fournisseurs lisent `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` ou `OPENROUTER_API_KEY` dans l’environnement. `CYSF_CHAT_PROVIDER`, `CYSF_CHAT_ENDPOINT` et `CYSF_CHAT_MODEL` préremplissent le panneau.

Le texte apparaît au fil de sa génération. **Annuler** arrête la génération ou demande l’arrêt du job actif. L’historique est stocké sous le répertoire privé de l’identité, avec une conversation par configuration de fournisseur et de modèle. Choisir **Nouvelle conversation** pour commencer sans restaurer. Un chemin de pièce jointe explicite permet d’ajouter un fichier de 4 Mio maximum, notamment HLSL ou une image acceptée par le fournisseur. Le chat propose toutes les opérations de CyShaderForge avec les droits de l’identité et l’autorisation d’écriture par message. L’installation et le rollback des overrides Unreal conservent leurs vérifications et transactions. `optimize` utilise le connecteur et l’URL `CYSF_LLM_URL` configurés par l’utilisateur.

### Piloter la fenêtre

Les outils `desktop_*` agissent sur la fenêtre ouverte, sur son thread d’interface. Ils utilisent l’identité qui a ouvert la fenêtre, y compris via le listener MCP si celui-ci est associé à cette identité.

- `desktop_state` et `desktop_read` donnent les sélections, brouillons HLSL et JSON, rapports, diagnostics et résultats des panneaux. `desktop_focus`, `desktop_open` et `desktop_new_demo` naviguent et ouvrent les documents.
- `desktop_update`, `desktop_select`, `desktop_preferences` et `desktop_configuration` pilotent les champs, variantes, cas de test, paramètres Unreal et Quest, préférences et fichiers de configuration.
- `desktop_project_draft` édite le brouillon. `desktop_save_project` le valide et l’enregistre. Ces deux commandes utilisent la révision retournée par `desktop_state`. Une édition concurrente ou une modification sur disque fait remonter un conflit.
- `desktop_run` lance une des opérations métier avec les valeurs du projet ou de l’expérience en cours et affiche son job dans la fenêtre. `desktop_list_jobs`, `desktop_present_job` et `desktop_cancel_job` permettent de retrouver, afficher et arrêter les jobs accessibles à cette identité.

### Agir dans un éditeur Unreal ouvert

Avec CyUEMCPSDK actif dans Unreal, générer la configuration locale de l’éditeur sélectionné à l’aide de son script `WriteMCPConfig.ps1`. Indiquer ce JSON dans le champ **Configuration MCP Unreal** de l’onglet **Assistant**, ou le passer au lancement avec `--unreal-mcp-config <fichier.json>`. Après connexion, les outils publiés par cet éditeur sont disponibles sous le préfixe `editor_`. Les changements suivent les droits et transactions de l’éditeur et l’autorisation d’écriture du message.

### Vérifier l’intégration localement

```powershell
$env:CYSF_DESKTOP_TEST = '1'
& $py -m pytest -q app/tests/test_desktop_actions.py app/tests/test_cymcp_integration.py app/tests/test_mcp.py app/tests/test_llm_transport.py -m 'not gpu'
```

Le test de fenêtre ouvre une copie du projet de démonstration. En Free, il lit le projet et modifie un fichier HLSL sans jeton, vérifie le rejet d’un argument invalide et d’une révision obsolète, puis lance un job. En Protégé, il vérifie le refus d’un appel sans jeton et l’accès avec un jeton valide. La suite couvre aussi le CLI local et connecté, MCP stdio et le chat avec un fournisseur local simulé. Définir `CYSF_UNREAL_RELAY` sur le chemin de `CyUEMCPRelay.exe` pour vérifier le transport du relais avec un serveur de test local. La validation de la modification d’une scène demande aussi un éditeur Unreal actif connecté.

`--mcp-clients <fichier.json>` ajoute des outils choisis d’un autre serveur, par exemple d’un inspecteur de shaders. Le fichier de configuration utilisateur est un tableau. Chaque valeur de `tools` vaut `true` pour une lecture ou `false` pour une modification.

```json
[
  {
    "prefix": "inspector",
    "url": "http://127.0.0.1:8877/mcp",
    "token_env": "INSPECTOR_MCP_TOKEN",
    "notifications": false,
    "tools": {"list_captures": true}
  }
]
```

Pour stdio, remplacer `url` et `token_env` par `command` (exécutable absolu) et `args` (tableau). Le pont découvre le catalogue paginé du serveur et charge le schéma des outils autorisés. Les outils apparaissent sous `prefix_nom`. Si le serveur publie des ressources, le champ facultatif `resources` accepte une liste d’URI exactes à exposer via `prefix_resources_read`. Les erreurs distantes sont renvoyées au modèle. Sur HTTP, `notifications: true` demande l’abonnement natif du SDK quand le serveur le négocie. Une reconnexion du chat recharge les autorisations et le catalogue.

## Réglages indépendants

| Réglage | Défaut | Effet |
| --- | --- | --- |
| **Découvrir les outils à la demande** | Activé | Recherche et chargement de schéma dans le chat. MCP conserve le catalogue complet et propose aussi `cy_tools_search`, `cy_tools_describe`, `cy_tools_call`. |
| **Contexte en Kio** | 256 | Budget d’historique transmis aux API. Zéro envoie le contexte intégral. Le SDK conserve les échanges outil/résultat ensemble et garde le système et le tour actif. L’historique complet reste en stockage privé. |
| `CYSF_MCP_CACHE_MS` | 30000 | TTL de découverte et des ressources compatibles. Les lectures métier et les mutations s’exécutent à chaque appel. Un client peut vider son cache et relire. |
| `CYSF_MCP_NOTIFICATIONS` | 1 | Active le journal de changements du SDK. `cysf://workspace/revision` évolue à la fin d’un job susceptible de modifier l’état. Les abonnements du SDK requièrent le protocole HTTP qui les négocie. Les clients stdio et anciens utilisent le TTL et la relecture. |
| `CYSF_MCP_INLINE_BYTES` | 32768 | Au-delà, `cy_tools_call` et le chat compact rendent une référence privée si le résultat entre dans les quotas du SDK. Un appel direct conserve sa sortie métier. |
| `CYSF_MCP_CHUNK_BYTES` | 32768 | Taille de lecture des ressources. Suivre `firstUri` puis `nextUri` jusqu’à récupération complète. |
| `CYSF_MCP_RESULT_TTL_MS` | 300000 | Rétention des références. Une référence expirée rend une erreur et ne rejoue aucune action. Les sorties des jobs persistants restent disponibles par `cy_get_job`. |
| `CYSF_MCP_SPOOL`, `CYSF_MCP_SPOOL_THRESHOLD`, `CYSF_MCP_DISK_BYTES` | 0, 1048576, 1073741824 | Active le spool privé `mcp-spool` sous le répertoire des jobs, avec seuil et quota distincts. Le SDK conserve en mémoire jusqu’à 64 Mio et 128 références. |
| `CYSF_MCP_METRICS` | 0 | Écrit les durées, volumes, statuts et indicateurs de cache dans `metrics.jsonl`. Seules les métadonnées techniques sont enregistrées. |

Le grep natif `cy_resources_grep` recherche les guides exposés sous `cysf://guide/`. Les fonctions HLSL et la mémoire utilisent leurs filtres et limites métier. Ripgrep et la recherche dans un dossier arbitraire sont désactivés dans le SDK. Les exports de l’application restent des bundles durables sur disque. Les lectures par morceaux concernent les résultats JSON référencés et les ressources publiées.
