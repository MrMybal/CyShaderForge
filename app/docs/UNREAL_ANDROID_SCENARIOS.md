# Declared camera plans for cooked Android scenes


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/scene-plan) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/scene-plan)

The Android renderer can execute a bounded, portable camera plan instead of the three default 64×64 views. Use it with `unreal_android_run` for repeated scene checks or with `unreal_android_scene_validate` for selected Material contribution validation. The map and APK remain explicit operation parameters; the plan declares cameras and optional rendering requirements.

The standalone core exchanges JSON and files. Unreal camera, component and shader-map types remain inside the optional native harness.

## Camera plan v1

[examples/unreal/android-scene-plan.v1.json](../../examples/unreal/android-scene-plan.v1.json) contains four controlled surface-scene views, including landscape and portrait targets. The authoritative schema is [unreal-android-scene-plan-v1.schema.json](../cyshaderforge/schemas/unreal-android-scene-plan-v1.schema.json).

```json
{
  "schemaVersion": 1,
  "kind": "CyShaderForge.AndroidScenePlan",
  "cases": [
    {
      "id": "front-wide",
      "width": 96,
      "height": 64,
      "location": [180, 0, 0],
      "rotation": [0, 180, 0],
      "fov": 60
    }
  ]
}
```

`location` is an Unreal world-space XYZ position in centimeters. `rotation` is `[pitch, yaw, roll]` in degrees, following `FRotator`; `fov` is the SceneCapture field of view in degrees. Camera IDs are unique without case sensitivity and contain 1–64 ASCII letters, digits, underscores or hyphens.

The contract permits 1–16 cases, dimensions 8–1024 per axis, and at most 1,048,576 pixels summed across all cases per phase. Positions are bounded to ±10,000,000, rotations to ±360, and FOV to 5–150. Unknown fields, non-finite values, duplicate IDs and oversized requests are rejected. The JSON file is bounded to 64 KiB.

These are BGRA8 `FinalColorLDR` readbacks. The harness uses 120 startup frames, two capture phases, three per-view warmups and seven GPU timestamp samples. The temporal-input extension adds one complete untimed plan pass before either phase; its exact counts are retained in `rendering_configuration.capture_policy` and checked against the declared case count. Earlier APKs retain their historical policy. Plans do not enable an unsupported render feature, change Mobile HDR, introduce a scene simulation replay, or supply missing shader resources.

The optional `rendering` block requires boolean `mobile_hdr`, `post_processing`, and `tone_mapper` together. Mobile HDR must match the cooked profile; the other two values select SceneCapture show flags. Optional integer `backbuffer_dither_bits` (0–32) controls quantization-dither amplitude within the isolated process, before warmup; it does not change target precision. Native receipts retain its effective value, actual flags, shading path, multiview CVar, feature level and capture source. Verification refuses missing or mismatched requested rendering metadata. See the [post-process workflow](UNREAL_ANDROID_POST_PROCESS.md), [HDR example plan](../../examples/unreal/android-post-process-plan.v1.json) and [filmic tonemapper plan](../../examples/unreal/android-post-process-tonemapper-plan.v1.json).

Each case can also declare integer `temporal_frame_index` (0–65535). The native harness applies both frame/output sequence overrides to that owned capture target and acknowledges ten view setups in each output's `temporal_replay`. Verification rejects a missing, malformed or mismatched acknowledgement, or an unrequested override. The case index is retained in Material assessments, memory context and export. It controls sequence inputs without changing dither amplitude; world time, simulation and XR poses remain uncontrolled. See [UNREAL_ANDROID_TEMPORAL.md](UNREAL_ANDROID_TEMPORAL.md) and the [eight-case temporal plan](../../examples/unreal/android-post-process-temporal-plan.v1.json).

## CLI, MCP/SDK and CyUI

Rebuild the Android native harness after updating its sources, then package a new qualification APK. The Android build script uses UBT `-gather` so newly added source files enter the native build rather than an old cached makefile.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-run ARCHIVED_APK --mode scene `
    --map /Game/CysfScene/SceneLit --scene-plan examples/unreal/android-scene-plan.v1.json `
    --destination data/my-lit-views

& $py app/cysf.py unreal-android-scene-validate EXPERIMENT `
    --variant CANDIDATE_ID --probe-variant PROBE_ID --apk ARCHIVED_APK `
    --map /Game/CysfScene/SceneLit --material /Game/CysfScene/M_Lit.M_Lit `
    --scene-plan examples/unreal/android-scene-plan.v1.json
```

MCP/SDK takes the parsed object in optional parameter `scene_plan`; the CLI reads the file named by `--scene-plan`. The CyUI **Quest / XR** tab provides **Camera plan JSON (optional)** for both scene operations and selected Material checks. A plan with compute mode is rejected before installing or launching the application.

The worker stores the plan beside each role's receipt, checks its device-side SHA256 after ADB transfer, and passes its path inside the unique qualification output directory. The native harness records both the parsed plan and its file SHA256. Independent verification checks the exact requested cameras, IDs, extents and reference/repeat coverage. A harness APK that ignores the new argument cannot pass as if it had executed the plan.

For Material validation, **every case in both repetitions must observe the separately compiled probe**. One off-object or unused-shader view makes the assessment inconclusive. The four roles use the same plan: original, candidate, probe and restored original. Exports retain the plan and can be reopened without its original external JSON file. Transformation memory includes the APK, map, Material and plan hash in the scene configuration; correctness alone supplies no measured-win score.

Omitting `scene_plan` keeps the previous three-camera behavior. Earlier saved proofs and exports remain independently verifiable.

## Material residency and scoped coverage

The updated harness inventories materials on mesh components attached to general actors and material blendables on post-process volumes. It deduplicates Material object paths and sorts resident records for repeatable comparisons. Static-mesh-only actor enumeration is no longer required.

This inventory helps locate the original native content hash in other kinds of scenes. It does not prove that every listed material, permutation, skeletal/instanced vertex factory, post-process pass or shader family contributes to the camera outputs. The native library may create an RHI shader that is never used by the measured pass. Only the probe demonstrates the stated image contribution.

Render settings matter. A movable light without shadows, a scene without baked lightmaps/volumetric lighting, or Mobile HDR settings can select another BasePass policy than a shader's name suggests. Successfully compiled resident permutations remain candidates until their probes are visible. Lighting, post-processing and XR configurations need their own representative qualification.

## Prepare once and resume qualification

The controlled BasePass qualifier supports `--kind surface` or `--kind lit`, an explicit `--shader-type`, `--vertex-factory`, `--permutation`, optional `--scene-plan`, and `--xr`. With several cooked jobs, select the intended exact job rather than taking the first catalog entry.

```powershell
$env:PYTHONPATH = 'app'
& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind lit --stage vertex `
    --shader-type TMobileBasePassVSFNoLightMapPolicy `
    --scene-plan examples/unreal/android-scene-plan.v1.json `
    --destination data/my-lit-qualification --prepare-only

# When the headset is ready, use the same configuration and destination:
& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind lit --stage vertex `
    --shader-type TMobileBasePassVSFNoLightMapPolicy `
    --scene-plan examples/unreal/android-scene-plan.v1.json `
    --destination data/my-lit-qualification --resume
```

`--prepare-only` captures/imports and compiles the controls without running the headset. `--resume` requires the same APK hash, compiler host, selected fixture/job, XR flag and camera plan. It independently verifies existing history, reuses completed correct/wrong verdicts, and retries incomplete roles. A failed control compilation can be proposed again without deleting the previous node. Fresh exports and dataset directories preserve earlier exports. The qualified controls have fixture-specific equivalence preconditions and are not proposed optimizations.

An `inconclusive` role is eligible for another attempt; it never becomes a correctness rejection merely because its coverage probe was absent. Device sleep/deadline errors remain separate attempts. Details of the underlying contribution validator are in [UNREAL_ANDROID_MATERIAL.md](UNREAL_ANDROID_MATERIAL.md).

## Executed qualification

On UE 5.5.4, Quest 3 / Adreno 740, Android 14, Vulkan 1.3.295, driver `810c66ceb7 / Idb4ff819d7`, the declared four-view example exercised `M_Lit`, `FLocalVertexFactory`, permutation 0:

| Selected mobile shader | Correct candidate | Wrong candidate | Probe changed pixels in the four views |
| --- | --- | --- | --- |
| `TMobileBasePassPSFNoLightMapPolicyLOCAL_LIGHTS_DISABLED` | Passed, zero differing channels | Rejected in every view | 697 / 1560 / 697 / 1126 |
| `TMobileBasePassVSFNoLightMapPolicy` | Passed, zero differing channels | Rejected in every view | 1046 / 2338 / 1046 / 1658 |

Both repetitions produced that coverage, and restored originals matched. These runs used non-XR scene mode. Other lighting policies had resident/native-created shaders but invisible probes and stayed inconclusive. A constant-color probe that removed required resource bindings was rejected by the ABI checks before execution. All those attempts remain in history.

The source qualification passed **415 CPU/transport tests**, **55 targeted contract checks**, and **one actual MCP plan/Material cycle** (82.31 s), including context-aware memory, export, session cleanup and reopening. Both earlier surface exports still verify. The current CyUI panel was launched and its four-view display inspected. Prepare-only/resume, reuse of verified completed verdicts, retention/recompilation of a failed probe, and refusal of a changed resume configuration were exercised.

Local generated evidence is under `data/unreal-quest/material-lit-plan-pixel-nolightmap/`, `data/unreal-quest/material-lit-plan-vertex-nolightmap/`, and `data/test-work/material-lit-plan-mcp/`; the local report is `data/reports/quest-camera-plans/VALIDATION.md`. These artifacts are ignored by Git. Tests qualify the named cases and device, with `benchmarked: false` and no speedup claim. The broader component/volume inventory does not qualify additional vertex factories or post-process contributions.
