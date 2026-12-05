---
id: installation
title: Installer et mettre à jour
description: Choisir une copie installée sous Windows ou préparer un checkout de développement.
section: Commencer ici
parent: overview
order: 1
sourceRevision: 5
previous: overview
next: quickstart
---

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
