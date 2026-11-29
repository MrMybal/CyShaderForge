---
id: overview
title: Comprendre CyShaderForge
description: Transformer un shader HLSL existant en expérience reproductible, puis choisir le résultat à conserver.
section: Commencer ici
order: 0
sourceRevision: 1
previous:
next: installation
---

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
