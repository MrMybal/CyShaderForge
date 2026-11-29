---
id: unreal-scenes
title: Validate a shader in an Unreal scene
description: Use repeated references and a visible probe to establish what the selected shader actually affects.
section: Unreal Engine
parent: unreal
order: 31
revision: 1
previous: unreal
next: unreal-ui
---

## Prepare representative inputs {#prepare}

Save the map and its assets. Capture a scene bundle using an explicit plan: map, material or shader selection, cameras, resolution and rendering settings. The bundle retains recursive dependencies, configuration, native module identities and resident shader identity. Changes require a fresh capture. Use a separate private project copy for existing-project trials.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-scene-capture SCENE_PLAN_JSON --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0 --destination NEW_SCENE
& $py app/cysf.py unreal-scene-validate EXPERIMENT --variant CANDIDATE_ID --probe-variant PROBE_ID --scene NEW_SCENE --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0
```

Replace capitals with actual paths/IDs from the native capture and compiled experiment. **Expected result:** retained per-view images, trial requests, native identities and an independently checked assessment.

## Why a probe is required {#validation}

The replay compares repeated originals, the candidate, a distinct visible coverage probe and the restored original. A matching candidate is meaningful only if the reference is stable and the probe demonstrates that the selected shader affects the declared views.

```diagram
{"type":"flow","title":"A scene decision","description":"Check reference stability and shader contribution before judging candidate images.","nodes":[{"id":"original","label":"Repeat original","x":0,"y":0},{"id":"candidate","label":"Render candidate","x":230,"y":0},{"id":"probe","label":"Show distinct probe","x":460,"y":0},{"id":"restore","label":"Restore original","x":690,"y":0}],"edges":[{"from":"original","to":"candidate"},{"from":"candidate","to":"probe"},{"from":"probe","to":"restore"}]}
```

An unstable reference or invisible probe is `inconclusive`. A stable, exercised candidate with wrong outputs is `rejected_outputs`. `passed` covers only the declared cases and exact context; it does not prove a game performance gain or grant cook authorisation.

## Extend the workload carefully {#providers}

Named UE 5.5.4/D3D12 trials cover Global vertex/pixel, Mesh Material vertex/pixel, lit materials and post-processing on the qualified GPUs. Additional vertex factories, Niagara, OCIO, Compute Framework and specialised shader maps need replay providers with representative resources and passes. The shared compiler hook captures context broadly, but each execution path needs its own scenario.

For repeated explicit rows, use [resumable scene suites](doc:campaigns#desktop). For UI-domain materials, use [Slate validation](doc:unreal-ui) rather than a world-camera plan.
