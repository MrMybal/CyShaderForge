---
id: quest
title: Exécuter un shader autonome sur Quest
description: Compiler sous Windows et exécuter le jeu d’essai Vulkan sur un appareil Android ARM64 autorisé.
section: Android et Quest
order: 40
sourceRevision: 1
previous: unreal-cook
next: unreal-android
---

Le runner autonome exécute compute, raster hors écran et RayQuery inline pris en charge sous le shell Android. Il partage projets, validation, mémoire et exports avec les expériences de bureau. Il ne remplace aucun shader d’un autre jeu installé. Les essais APK Unreal cuits utilisent un [harnais distinct](doc:unreal-android).

## Préparer le worker {#build}

Exécutez d’abord le setup Windows. Installez platform-tools Android, un NDK, Ninja et CMake 3.24+. Compilez avec `powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1`. La découverte du SDK utilise `ANDROID_HOME`, `ANDROID_SDK_ROOT`, puis le dossier SDK local Windows. Le script n’installe pas de paquets SDK.

La sortie est `runtime/android-arm64/cysf-vulkan-worker`, ARM64/API 29+, avec reçu de build. `CYSF_ANDROID_WORKER` et `CYSF_ADB` sélectionnent des chemins explicites. Un reçu voisin doit correspondre au hash du worker choisi.

## Autoriser et connecter {#connect}

Activez mode développeur et débogage USB, connectez le casque et acceptez l’autorisation de débogage dedans. Vérifiez `adb devices`. La sélection automatique demande exactement un appareil autorisé ; sinon fournissez `--android-device SELECTOR`.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py devices --backend vulkan --execution-target android
& $py app/cysf.py capabilities --backend vulkan --execution-target android
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

**Résultat attendu :** l’identité du GPU Android apparaît, les cas référence/correct/incorrect sont évalués sur l’appareil et un export reprenable est produit. Un temps ADB n’est pas un temps GPU.

## Garder la cible d’exécution {#run}

Utilisez `app/demo/project.vulkan.cysf.json` avec `run` et gardez `--execution-target android` sur run/candidate/compile/optimise. Le projet choisit Vulkan ; l’opération choisit Android. Il n’existe pas de repli vers le bureau. Reprendre une expérience Android demande les mêmes identités périphérique/firmware/compilateur/worker.

Les rapports séparent timestamps GPU et temps muraux d’envoi/processus/récupération et conservent les identités Android/SoC/pilote/compilateur. Les relevés batterie/thermiques peuvent être absents ; la température batterie n’est pas celle du GPU. Horloges, puissance et charge XR ne sont pas contrôlées. Répétez dans des conditions représentatives avant d’interpréter un gain.

L’annulation arrête la passerelle possédée et tente de nettoyer son dossier d’essai unique. Une déconnexion peut empêcher le nettoyage immédiat ; le délai côté appareil borne un essai actif lorsqu’il est disponible. Les autres applications ne sont pas arrêtées. Pour les erreurs, consultez le [diagnostic ADB](doc:troubleshooting#adb).
