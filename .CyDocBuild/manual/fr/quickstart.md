---
id: quickstart
title: Réaliser une première expérience
description: Valider la référence, comparer un candidat correct et un incorrect, puis exporter.
section: Commencer ici
parent: overview
order: 2
sourceRevision: 1
previous: installation
next: results
---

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
