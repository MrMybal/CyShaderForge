---
id: campaigns
title: Prepare and resume validation campaigns
description: Freeze explicit rows, preview upcoming Android work and preserve each decision on resume.
section: Automation
parent: assistant
order: 21
revision: 1
previous: unreal-android
next: troubleshooting
---

## Desktop scene suites {#desktop}

A suite lists compiled variant/scene/probe selections. `unreal-scene-suite-create` snapshots experiments and scene bundles. `unreal-scene-suite-run` accepts engine/host and `--max-items`; inspect and export with the matching commands. Backend/adapter are fixed at creation. **Scènes en lot** presents the same workflow. Finished rows are preserved; inspect passed, rejected and inconclusive counts separately.

## Android campaign rows {#android}

| `kind` | Frozen inputs and process roles |
| --- | --- |
| Material scene (default) | One APK, map/material, candidate/probe, camera plan; original/candidate/probe/restored |
| `global_compute` | Original/candidate APK pair for `FCysfRuntimeProbeCS`; seven fixed sizes and 64 guards |
| `buffer_compute` | One APK and UnrealBufferComputePlan; original/candidate/restored |
| `texture_compute` | One APK and UnrealTextureComputePlan; original/candidate/restored |

Declare rows with the correct ABI. Compute rows reject unrelated scene/probe/XR/tolerance options. CLI/CyUI row files may use `scene_plan_file` or `compute_plan_file`, relative to that file. SDK/MCP supplies the resolved inline plan. Creation makes verified snapshots and deduplicates APKs by SHA256; the original input directories may subsequently disappear.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-campaign-create ROWS_JSON --destination NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-preview NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-run NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-inspect NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-export NEW_CAMPAIGN NEW_EXPORT
```

## Preview and resume {#resume}

Preview verifies local snapshots and selects the same upcoming rows as the runner. It lists roles, readbacks, APK identities and XR requirements, without ADB, compilation or a new attempt. `inputs_verified: true` is compatible with `device_checked: false`; it is not a headset readiness test or a duration estimate.

`--max-items` limits new rows. Completed `passed`, `rejected_outputs` and `inconclusive` rows stay complete. Technical `error` rows require `--retry-errors`. Cancellation leaves the row pending with a retained attempt; an interrupted row restarts its entire role sequence. Do not credit partial rows as validated. Locks prevent concurrent writers.

## Retained evidence and portable export {#retained}

A row only imports an old validation when you explicitly supply `validation_id` and its complete request matches. Imported evidence has `origin: retained` and its original timestamp; a new device run has `origin: run`. Reusing evidence is not a fresh measurement.

Inspection rechecks identities and underlying readbacks. Export preserves APKs, SQLite backups, raw evidence and checksums. Export before MCP cleanup. A resumed export first verifies and archives its previous checksum receipt; export again after new attempts. Campaign results remain separated by actual hardware and rendering/input configuration. No campaign status promotes correctness-only evidence into performance wins.
