---
id: campaigns
title: Préparer et reprendre les campagnes de validation
description: Figer les lignes explicites, prévisualiser les essais Android et conserver chaque décision à la reprise.
section: Automatisation
parent: assistant
order: 21
sourceRevision: 1
previous: unreal-android
next: troubleshooting
---

## Suites de scènes de bureau {#desktop}

Une suite énumère des sélections compilées variante/scène/sonde. `unreal-scene-suite-create` fige expériences et bundles de scènes. `unreal-scene-suite-run` accepte moteur/hôte et `--max-items` ; inspectez et exportez avec les commandes correspondantes. Backend/adaptateur sont fixés à la création. **Scènes en lot** propose le même parcours. Les lignes terminées sont conservées ; lisez séparément réussites, rejets et indéterminations.

## Lignes de campagne Android {#android}

| `kind` | Entrées figées et rôles des processus |
| --- | --- |
| Scène Material (par défaut) | Un APK, carte/matériau, candidat/sonde, plan de caméras ; original/candidat/sonde/restauré |
| `global_compute` | Paire APK original/candidat pour `FCysfRuntimeProbeCS` ; sept tailles fixes et 64 gardes |
| `buffer_compute` | Un APK et UnrealBufferComputePlan ; original/candidat/restauré |
| `texture_compute` | Un APK et UnrealTextureComputePlan ; original/candidat/restauré |

Déclarez les lignes avec la bonne ABI. Les lignes compute refusent les options scène/sonde/XR/tolérance sans rapport. Les fichiers CLI/CyUI peuvent utiliser `scene_plan_file` ou `compute_plan_file`, relatifs à ce fichier. SDK/MCP fournit le plan inline résolu. La création fige des copies vérifiées et déduplique les APK par SHA256 ; les dossiers d’entrée originaux peuvent ensuite disparaître.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-campaign-create ROWS_JSON --destination NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-preview NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-run NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-inspect NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-export NEW_CAMPAIGN NEW_EXPORT
```

## Prévisualiser et reprendre {#resume}

L’aperçu vérifie les instantanés locaux et choisit les mêmes prochaines lignes que le runner. Il liste rôles, lectures, identités APK et besoins XR, sans ADB, compilation ni nouvelle tentative. `inputs_verified: true` est compatible avec `device_checked: false` ; ce n’est ni un test de disponibilité du casque ni une estimation de durée.

`--max-items` limite les nouvelles lignes. Les lignes `passed`, `rejected_outputs` et `inconclusive` restent terminées. Les lignes techniques `error` demandent `--retry-errors`. Une annulation laisse la ligne en attente avec une tentative conservée ; une ligne interrompue recommence toute sa séquence de rôles. Aucun résultat partiel n’est crédité comme validé. Des verrous empêchent les écritures concurrentes.

## Preuves conservées et export portable {#retained}

Une ligne n’importe une ancienne validation que si vous fournissez explicitement `validation_id` et que sa requête complète correspond. La preuve importée porte `origin: retained` et son horodatage original ; un nouvel essai appareil porte `origin: run`. Réutiliser une preuve n’est pas une mesure fraîche.

L’inspection revérifie identités et lectures sous-jacentes. L’export conserve APK, sauvegardes SQLite, preuves brutes et empreintes. Exportez avant le nettoyage MCP. La reprise d’un export vérifie et archive d’abord son ancien reçu d’empreintes ; exportez de nouveau après les essais. Les résultats restent séparés par matériel réel et configuration de rendu/entrée. Aucun statut de campagne ne transforme une preuve de conformité seule en gain de performances.
