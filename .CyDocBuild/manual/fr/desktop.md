---
id: desktop
title: Se repérer dans l’application
description: Ouvrir un projet, enregistrer les modifications, consulter les variantes et choisir le panneau utile.
section: Expériences
order: 10
sourceRevision: 1
previous: results
next: experiments
---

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
