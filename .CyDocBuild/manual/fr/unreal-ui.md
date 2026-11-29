---
id: unreal-ui
title: Tester les matériaux UI dans un projet privé
description: Rejouer un SImage Slate avec dimensions, teinte et temps de jeu déclarés.
section: Unreal Engine
parent: unreal
order: 32
sourceRevision: 1
previous: unreal-scenes
next: unreal-materials
---

## Préparer une copie {#project}

Utilisez un projet enregistré et son moteur correspondant. Le script copie les entrées, préserve les octets de configuration et enregistre les empreintes. Il ajoute le connecteur et, pour un projet uniquement Blueprint, un petit module hôte. Les destinations existantes et chemins de recherche externes de plugins sont refusés ; intégrez d’abord les plugins requis dans un projet privé.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealEngine/UE_5.5'
& $py integrations/unreal/prepare_project.py --project C:/Projects/MyGame/MyGame.uproject --engine $engine --destination data/my-game-trial
./integrations/unreal/build.ps1 -Engine $engine -HostProject data/my-game-trial/MyGame.uproject
```

## Déclarer les cas UI {#cases}

Partez de `examples/unreal/ui-material-scene-plan.v1.json`. `rendering.capture_source: ui_material` dessine un Material UI comme `SImage` Slate via `FWidgetRenderer`. Chaque cas déclare identifiant, largeur, hauteur et teinte RGBA dans [0,1]. Pour figer le temps de jeu, fournissez `time_seconds` dans [0,3600] sur tous les cas ; les mélanges avec/sans temps sont rejetés. Transformations/FOV de caméras et flags du renderer du monde ne font pas partie de ce profil.

## Isoler le Material {#material-only}

`examples/unreal/ui-material-only-plan.v1.json` impose une `map` vide et `rendering.material_only: true`. Il charge seulement le Material cible et ses dépendances, sans compiler les matériaux sans rapport de la carte cible. Il démarre toujours le vrai RHI éditeur et le renderer Slate. Le reçu doit confirmer `material_only: true` et `target_map_loaded: false`. Un moteur froid peut encore passer du temps à compiler les shaders globaux.

Capturez avec `unreal-scene-capture`, sélectionnez les jobs réels avec `unreal-jobs`, puis suivez la [validation en scènes](doc:unreal-scenes#validation). Les types exercés sont `TSlateMaterialShaderPSDefault` et `TSlateMaterialShaderVSfalse` non instancié ; vérifiez l’inventaire réel. Les dépendances obligatoires manquantes font échouer la capture. Les références facultatives absentes sont enregistrées et leur apparition ultérieure demande une recapture.

**Résultat attendu :** cas SImage déclarés stables, sonde visible, bon candidat accepté et mauvais rejeté. Les essais UE 5.5.4 nommés couvrent D3D12 et Vulkan SM5/SM6 sur RTX 3090 et AMD intégré. Ils ne reproduisent ni widgets complets, ni comportement temps réel non contrôlé, ni shaders UI instanciés, ni UI mobile.
