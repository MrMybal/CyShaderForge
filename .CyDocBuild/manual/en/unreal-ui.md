---
id: unreal-ui
title: Test UI materials in a private project
description: Replay a Slate SImage with declared dimensions, tint and game time.
section: Unreal Engine
parent: unreal
order: 32
revision: 1
previous: unreal-scenes
next: unreal-materials
---

## Prepare a copy {#project}

Use a saved project and its matching engine. The preparation script copies inputs, preserves configuration bytes and records hashes. It adds the connector and, for blueprint-only projects, a small host module. Existing destinations and external plugin search directories are rejected; vendor needed plugins into a private project first.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealEngine/UE_5.5'
& $py integrations/unreal/prepare_project.py --project C:/Projects/MyGame/MyGame.uproject --engine $engine --destination data/my-game-trial
./integrations/unreal/build.ps1 -Engine $engine -HostProject data/my-game-trial/MyGame.uproject
```

## Declare the UI cases {#cases}

Use `examples/unreal/ui-material-scene-plan.v1.json` as the plan. `rendering.capture_source: ui_material` draws a UI-domain Material as a Slate `SImage` through `FWidgetRenderer`. Each case declares ID, width, height and RGBA tint in [0,1]. To freeze game time, give every case `time_seconds` in [0,3600]; mixed timed/untimed cases are rejected. World camera transforms/FOV and world renderer flags do not belong in this profile.

## Isolate the Material {#material-only}

`examples/unreal/ui-material-only-plan.v1.json` sets an empty `map` and `rendering.material_only: true`. It loads only the target Material and dependencies, avoiding unrelated target-map Material compilation. It still starts the real editor RHI and Slate renderer. The receipt must acknowledge `material_only: true` and `target_map_loaded: false`. A cold engine can still spend time compiling global shaders.

Capture using `unreal-scene-capture`, select actual jobs with `unreal-jobs`, then follow [scene validation](doc:unreal-scenes#validation). The exercised types are `TSlateMaterialShaderPSDefault` and non-instanced `TSlateMaterialShaderVSfalse`; check the actual inventory. Missing required assets fail capture. Optional missing references are recorded, and appearing later requires recapture.

**Expected result:** stable declared SImage cases, a visible probe, a correct candidate accepted and an incorrect candidate rejected. Named UE 5.5.4 trials cover D3D12 and Vulkan SM5/SM6 on RTX 3090 and AMD integrated graphics. They do not reproduce complete widgets, uncontrolled realtime behaviour, instanced UI shaders or mobile UI.
