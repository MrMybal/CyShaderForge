---
id: results
title: Interpréter les validations et les temps
description: Distinguer sorties conformes, mesures exploitables et conclusions demandant une validation hôte.
section: Expériences
parent: desktop
order: 12
sourceRevision: 1
previous: quickstart
next: desktop
---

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
