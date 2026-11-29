---
id: unreal
title: Start an Unreal shader experiment
description: Capture a native compiler context, select a real job and validate in the appropriate host path.
section: Unreal Engine
order: 30
revision: 1
previous: assistant
next: unreal-scenes
---

The optional plugin and bridge keep engine types outside the standalone core. A compiler capture preserves the shader family, stage, permutation, vertex factory, pipeline and exact engine/compiler-build identity. It is not automatically a portable GPU replay.

## Prepare the host and capture {#capture}

Use your licensed Unreal installation and the supplied host or a private project copy. Build the plugin with the matching engine:

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$py = './runtime/python/Scripts/python.exe'
$ue = 'C:/UnrealEngine/UE_5.5'
$hostProject = (Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
& $py app/cysf.py unreal-capture catalog --engine $ue --host-project $hostProject --destination data/ue-catalog
& $py app/cysf.py unreal-capture global --shader-type FCysfSmokeCS --engine $ue --host-project $hostProject --destination data/ue-job
& $py app/cysf.py unreal-import data/ue-job --destination data/ue-experiment
& $py app/cysf.py unreal-prepare data/ue-experiment --strategy redundant_math
```

**Expected result:** a native capture and an experiment with its exact context. Submit complete preprocessed candidate HLSL using `unreal-propose ... --engine ... --host-project ...`; inspect with `unreal-inspect` and export with `unreal-export`. Native compilation alone does not establish output correctness.

## Select a target deliberately {#targets}

Global explicit-target capture uses null RHI and a declared format, independent of an editor GPU. Defaults are `PCD3D_SM6` or Vulkan SM5/SM6; `--shader-format` takes priority, including Android formats. Check permutation applicability and compiler module availability. A listed format is not proof that the GPU or SDK can execute it.

UE 5.5, 5.6, 5.7 and 5.8 plugin build/load and Global capture/compile have been exercised. Scene/cook qualifications remain tied to their named engine versions. Recapture after a build identity changes.

## Match a workload {#workloads}

Use `unreal_workloads` to discover available validation adapters. Controlled compute/raster/Material fixtures exercise declared ABIs. [Scene validation](doc:unreal-scenes) checks selected resident shaders; [Slate UI](doc:unreal-ui) uses its own profile. Native compile batches and scene suites retain explicit job/variant selections; they do not infer scene coverage from a shader catalogue.

## Inspect Material assets {#assets}

Asset inventory reports maps, Mesh component materials and post-process blendables. Select an actual native compiler job with its type/stage/permutation/vertex factory. Inventory membership does not prove that the material contributes to a view. Generated Material evaluation can first use [differential replay](doc:unreal-materials#differential), then needs native host validation. Durable application uses the separate [source-engine cook path](doc:unreal-cook).
