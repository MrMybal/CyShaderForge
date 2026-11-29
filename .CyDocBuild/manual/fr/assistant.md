---
id: assistant
title: Utiliser l’assistant, le CLI et MCP
description: Connecter un modèle avec outils ou un client externe et suivre les tâches asynchrones jusqu’à leur fin.
section: Automatisation
order: 20
sourceRevision: 1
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

Pour un éditeur Unreal ouvert, fournissez la configuration exportée par CyUEMCPSDK dans **Configuration MCP Unreal** ou par `--unreal-mcp-config`. Les outils de l’éditeur choisi apparaissent sous `editor_`. Cette connexion est distincte des workers GPU autonomes et demande l’éditeur correspondant ouvert.

## Connecter un client MCP externe {#mcp}

Lancez `CyShaderForge.exe --mcp-port 8766`. Avec le profil **Free** par défaut, connectez-vous à `http://127.0.0.1:8766/mcp` sans jeton. Les opérations enregistrées sont disponibles sans confirmation supplémentaire. Le serveur écoute en loopback et valide les arguments dans chaque profil. `/.well-known/cymcp` publie les métadonnées de découverte, dont les exigences de jeton.

Pour imposer un jeton et les permissions de l’identité, définissez `CYSF_MCP_TOKEN` et lancez avec `--mcp-profile protected_access`. Les choix explicites sont sauvegardés par dossier de données. Les profils sont `free` (sans jeton ni restriction d’opérations), `local_controlled` (permissions d’opérations sans jeton), `token_only` (jeton sans restriction d’opérations) et `protected_access` (les deux). Consultez la configuration choisie avant connexion.

Le serveur stdio autonome démarre avec `runtime/python/Scripts/python.exe app/tool.py --data-dir data/mcp mcp`. Adaptez `app/mcp.example.json` aux chemins absolus de votre installation. Le CLI peut se connecter à une fenêtre ouverte par `--connect http://127.0.0.1:8766/v1`.

## Suivre le cycle de la tâche {#jobs}

1. Appelez `op_run` avec projet/périphérique dans `parameters`.
2. Interrogez la tâche renvoyée avec `cy_get_job` jusqu’à un état final.
3. Appelez `op_prepare`, produisez le HLSL complet, puis soumettez `op_propose` avec parent et métadonnées de changement.
4. Attendez de nouveau ; examinez validation et mesures avant la branche suivante.
5. Exportez vers un dossier durable avant que `cy_finish_task` supprime les fichiers temporaires.

Le connecteur HTTP facultatif pour `optimize` utilise `CYSF_LLM_URL`, `CYSF_LLM_MODEL` et éventuellement `CYSF_LLM_API_KEY`. Il est distinct de MCP. Aucun fournisseur ou modèle n’est requis pour tester les candidats fournis ou utiliser les shaders exportés.
