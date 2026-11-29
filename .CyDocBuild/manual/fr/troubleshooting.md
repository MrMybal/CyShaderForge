---
id: troubleshooting
title: Résoudre un résultat inattendu
description: Partir du symptôme, vérifier sa cause et reconnaître une correction réussie.
section: Aide
order: 70
sourceRevision: 1
previous: campaigns
next:
---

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
