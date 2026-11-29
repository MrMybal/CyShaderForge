---
id: integration
title: Intégrer une application hôte
description: Exporter un contexte portable explicite et appliquer un résultat revu après vérification des identités sources.
section: Référence
parent: project-format
order: 62
sourceRevision: 1
previous: pipelines
next:
---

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
