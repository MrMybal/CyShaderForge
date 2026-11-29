# Démonstrateur Unreal complet depuis les sources


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-cook/source-engine) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-cook/source-engine)

Le parcours qualifié utilise Windows, Visual Studio 2022 avec C++, Windows SDK, UE **5.5.4-release** et un hôte privé. L’accès au dépôt source Epic est nécessaire. La qualification conserve le commit `f05afee3d173d875e6c92ca5999efd9f6eb254e4` ; le changelist zéro d’un build source est conservé dans les rapports.

## Préparer le moteur et l’hôte

Réutiliser un moteur source déjà installé et fournir explicitement son chemin. CyShaderForge n'a pas besoin de conserver un moteur dans son dossier `external` et les opérations de qualification ne téléchargent pas Unreal. Avant toute installation supplémentaire ou copie volumineuse, vérifier les installations disponibles et obtenir l'accord de l'utilisateur avec une estimation de l'espace nécessaire. Les ressources de compilation d'AutomationTool doivent aussi être présentes : exclure toutes les dépendances iOS peut retirer deux images embarquées exigées par son projet C#, même pour un packaging Windows.

```powershell
$py='./runtime/python/Scripts/python.exe'
$engine='D:/UE-Source'
& $py integrations/unreal/generate_engine_patch.py --engine $engine --destination data/rendercore.patch
git -C $engine apply --check C:/Projects/CyShaderForge/data/rendercore.patch
git -C $engine apply C:/Projects/CyShaderForge/data/rendercore.patch
& $py integrations/unreal/prepare_host.py --engine $engine --destination data/source-host --minimal --harness
```

Le patch ajoute des événements thread safe avant le stripping, une contribution aux clés de shader maps et la finalisation native des captures modifiées. Il ne désactive pas les contrôles numériques ni les erreurs du compilateur. `prepare_host.py` crée un nouveau projet, copie les sources du plugin avec leurs propres outputs de build, utilise les réglages du moteur courant et retire le jeton de file server de cette fixture. Le projet d’origine reste intact.

Compiler les trois cibles dans une même invocation évite de modifier simultanément l’assembly des règles du même projet :

```powershell
$hostProject=(Resolve-Path data/source-host/ShaderForgeHost.uproject).Path
& "$engine/Engine/Build/BatchFiles/Build.bat" `
  "-Target=ShaderForgeHostEditor Win64 Development -Project=$hostProject" `
  "-Target=ShaderForgeHost Win64 Development -Project=$hostProject" `
  '-Target=ShaderCompileWorker Win64 Development' -NoDebugInfo -MaxParallelActions=8 -WaitMutex
```

Le plugin compile ses unités C++ séparément : le résultat ne dépend pas de l’adaptive unity build ni du statut Git des fichiers. Les commandlets terminent les compilations asynchrones avant de fermer leurs modules. Attendre une compilation réussie avant de lancer l’hôte.

Pour un premier cook de contrôle, ne cibler que **PCD3D_SM6 / D3D12** dans les paramètres Windows de l’hôte. Les caches Vulkan/SM5 sont des configurations distinctes et peuvent coûter beaucoup de compilation initiale. Cela ne change pas les formats acceptés par l’orchestrateur.

## Global compute : jusqu’au jeu packagé

```powershell
& $py app/scripts/qualify_unreal_cook.py --engine $engine --host-project $hostProject --destination data/my-source-cook
./integrations/unreal/qualify_packaged.ps1 -Engine $engine -HostProject $hostProject -QualificationDirectory data/my-source-cook -Adapters 0,1
```

Le premier script capture `FCysfRuntimeProbeCS` pendant un vrai cook, compile une variante groupshared et une variante fausse, exécute les deux contre l’oracle entier, prépare puis installe le paquet validé et exige son application dans l’audit du recook. Le second stage ces sorties précises, avec le Game du même build source, et exige le hash exact dans la shader map du jeu. Adapter `-Adapters` aux cartes présentes sur le poste.

Les expériences sont persistantes. `--resume` permet de reprendre la phase de validation après une interruption précédant l’installation, en conservant les anciens essais. Ne pas remplacer les sources/compilateurs d’une capture : les empreintes de Build.version et RenderCore sont vérifiées.

## Material/Mesh Material : jusqu’au cook

```powershell
& $py app/scripts/qualify_unreal_material_cook.py --engine $engine --host-project $hostProject --destination data/my-material-cook --adapter 0
```

Ce parcours crée une scène standard, capture le véritable job BasePass pixel du cook, retrouve exactement son code résident, exécute les trois vues avec référence répétée/restaurée et sonde, rejette une mauvaise candidate, installe l’override puis vérifie son application au recook. Le jeu complet et les autres passes exigent leurs scènes propres ; aucune mesure de gain n’est effectuée.

## Fichiers et reprise

`qualification.json` concerne le cook ; `runtime-qualification.json` ajoute la preuve du jeu cuit sans réécrire ce reçu. `experiment/` et `export/` conservent l’historique, les sources, erreurs, compilations et validations. `override-package/` contient les preuves installables. `reference-cook/` et `candidate-cook/` conservent leurs audits et sorties. Les données GPU brutes sont revérifiables indépendamment.

Les installations se font uniquement dans `Config/CyShaderForge` du projet hôte, avec transactions sous `Saved/CyShaderForge/OverrideTransactions`. Annuler les transactions dans l’ordre inverse de leur installation ; un rollback refuse d’écraser une modification ultérieure. Aucun script ne modifie un moteur Installed Build.

Les [qualifications effectivement exécutées](../../data/reports/unreal019/VALIDATION.md) restent plus précises que cette procédure générale : UE 5.5 source pour cook/runtime, versions installées 5.5–5.8 pour chargement et compilation, RTX 3090 et AMD intégré pour les parcours indiqués. Intel, Quest/Android et le RHI Vulkan Unreal ne sont pas déclarés qualifiés par ces essais.

## Revérifier la livraison sans Unreal

```powershell
& $py app/scripts/audit_unreal019.py --output data/my-unreal019-audit.json
```

L’audit ouvre les historiques en lecture seule, recalcule les validations conservées et l’oracle du jeu depuis les buffers bruts, contrôle les exports, les sorties du cook, les archives natives, le paquet et le manifeste du code. Il consulte les rapports de tests et les qualifications des quatre versions. Il ne relance aucun essai GPU et refuse de remplacer un reçu existant. Conserver les dossiers de preuves référencés dans `data/reports/unreal019/integrity-audit.json` ; l’export MCP final reste sous `data/test-work/unreal019-mcp-release2`.
