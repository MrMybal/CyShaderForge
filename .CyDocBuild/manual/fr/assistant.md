---
id: assistant
title: Utiliser l’assistant, le CLI et MCP
description: Connecter un modèle avec outils ou un client externe et suivre les tâches asynchrones jusqu’à leur fin.
section: Automatisation
order: 20
sourceRevision: 4
previous: memory
next: unreal
---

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
