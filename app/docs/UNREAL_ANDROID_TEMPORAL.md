# Declared temporal indices for Android scene captures


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/temporal) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/temporal)

An Android camera case can optionally declare `temporal_frame_index`, an integer from 0 through 65535. The harness sets Unreal's public `FSceneView.OverrideFrameIndexValue` and `OverrideOutputFrameIndexValue` to that value for this capture. Omitting it retains the renderer's advancing sequences.

This supports controlled comparisons of sequence-dependent rendering without reducing quantization-dither amplitude. It does not freeze world time, animation, particles, simulation, XR poses or the compositor. Temporal AA, motion blur and eye adaptation remain disabled in the existing capture workload. A shader depending on other uncontrolled state can still fail repeatability and remain inconclusive.

## Plan and execution contract

[android-post-process-temporal-plan.v1.json](../../examples/unreal/android-post-process-temporal-plan.v1.json) declares Mobile HDR, post-processing and filmic tonemapper enabled, with `backbuffer_dither_bits: 0` (Unreal's automatic amplitude). It tests the same four camera configurations at temporal indices 0 and 3, for eight independently checked cases:

```json
{
  "id": "front-64-f3",
  "width": 64,
  "height": 64,
  "location": [180, 0, 0],
  "rotation": [0, 180, 0],
  "fov": 60,
  "temporal_frame_index": 3
}
```

This is a backward-compatible optional field in [AndroidScenePlan v1](../cyshaderforge/schemas/unreal-android-scene-plan-v1.schema.json). Existing limits still apply: 1–16 uniquely named cases, bounded camera values, at most one million pixels per phase, and a 64 KiB plan file. Invalid requests fail before execution. The portable core contains JSON and files; Unreal view-extension types remain in the native harness.

The view extension checks the exact owned render-target pointer and `bIsSceneCapture` before setting either override. It excludes viewport contexts and is deactivated before releasing the capture target. It does not alter the main game view or XR tracking. The Android harness must be rebuilt after updating these sources; an old APK cannot silently ignore the new request.

Each requested case retains `temporal_replay` in both native output rows:

```json
"temporal_replay": {
  "frame_index": 3,
  "output_frame_index": 3,
  "view_setups": 10
}
```

These fields acknowledge values installed into the engine's view-override API and the ten view setups (three per-case warmups plus seven timestamped captures). They are not a separate GPU-uniform readback. Independent verification requires the exact integer indices and setup count, complete reference/repeat coverage, and agreement with the transferred plan. Missing, malformed, mismatched or unrequested replay metadata is rejected. Actual scene output validation and a visible probe in every case remain mandatory.

The new harness also visits the entire declared plan once before either measured/readback phase, with ten unmeasured captures per case. This settles allocations and caches shared between different extents. Its native `rendering_configuration.capture_policy` records `plan_warmup_cycles: 1`, the actual `plan_warmup_captures` (80 for this eight-case plan), `per_case_warmup: 3` and `per_case_repetitions: 7`. Verification checks these counts against the plan; the policy must match across original/candidate/probe/restored runs and remains in memory/export. Earlier harnesses without this optional metadata retain their historical policy. Warmup output is not used as a reference or included in the GPU samples.

The Material assessment retains the index alongside each case. Its scene context includes the exact plan hash, APK and rendering configuration, keeping different declared temporal inputs distinct in transformation memory and exported evidence. Existing proofs without temporal overrides remain verifiable.

## Reproduce

Use the private HDR source-engine host, runtime-library hook and APK preparation described in [UNREAL_ANDROID_POST_PROCESS.md](UNREAL_ANDROID_POST_PROCESS.md). Compile controls before involving the headset wearer:

```powershell
$env:PYTHONPATH = 'app'
$py = './runtime/python/Scripts/python.exe'
$plan = 'examples/unreal/android-post-process-temporal-plan.v1.json'

& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind post_process --stage pixel `
    --scene-plan $plan --destination data/my-temporal-pixel --prepare-only
& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind post_process_uv --stage vertex `
    --scene-plan $plan --destination data/my-temporal-vertex --prepare-only

# When the headset is ready, keep the same configuration and directories:
& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind post_process --stage pixel `
    --scene-plan $plan --destination data/my-temporal-pixel --resume
& $py app/scripts/qualify_unreal_android_material.py --engine UE_SOURCE `
    --host-project HOST_UPROJECT --apk ARCHIVED_APK --kind post_process_uv --stage vertex `
    --scene-plan $plan --destination data/my-temporal-vertex --resume
```

The same parsed plan is accepted by SDK/MCP `unreal_android_scene_validate`, CLI `unreal-android-scene-validate`, and CyUI's **Quest / XR** camera-plan field. CyUI displays each retained temporal index with its case verdict. A correct shader export has no AI runtime dependency.

A successful comparison qualifies the declared cases, not all game frames, temporal effects or complete intermediate HDR buffers. The output remains BGRA8, numerical tolerances are unchanged, and contribution/correctness checks do not authorize production cook replacement or establish a performance gain. Hardware qualification results must be reported separately from implementation availability.

## Executed qualification

On 2026-11-06, UE 5.5.4 / Quest 3 / Adreno 740 / Android 14 API 34 / Vulkan 1.3.295, driver `810c66ceb7 / Idb4ff819d7`:

| Stage, permutation 0, no vertex factory | Correct control | Incorrect control | Probe changed pixels, frame 0 / frame 3 |
|---|---|---|---|
| `M_PostProcess_RGB`, `FPostProcessMaterialPS` | Passed, maximum BGRA8 channel error 0 | Rejected outputs | 808, 1801, 808, 1276 / 808, 1798, 808, 1276 |
| `M_PostProcess_UV`, `FPostProcessMaterialVS` | Passed, maximum BGRA8 channel error 0 | Rejected outputs | 1296, 2895, 1299, 2045 / 1297, 2895, 1298, 2044 |

Every reference/repeat probe count agrees. Original references repeat and restore with no failed channels. Correct native binaries differ from the original and preserve resource bindings. The standalone reference has 3070, 4665, 4577 and 4844 changed pixels between indices 0 and 3 in the matching camera configurations: the temporal patterns differ while each declared input is reproducible.

The native policy records one complete 80-capture untimed plan warmup, followed by the two eight-case capture phases. The earlier index-only APK still had an unstable first view; that attempt remains preserved. A separate four-view reference without temporal overrides also passes after the full-plan warmup. That additional reference-only check does not qualify selected shader substitutions for advancing sequences.

The final APK SHA256 is `418822d8bb94301010998cea573a88511a359e20c121f50e095c8d8919ac7dde`; `libUnreal.so` SHA256 is `cdbec93061a5f577330c1ff463ecfee75e2cdbaebff57b0f3e158e67cf2aae63`. Evidence is in `data/unreal-quest/post-process-temporal-warm-pixel/` and `post-process-temporal-warm-vertex/`, with original compile inputs/options, exact hashes, all four roles, raw readbacks, errors, timings and reopenable exports.

The regression passes **462 software tests**, with 12 opt-in tests skipped and 89 hardware cases deselected. A real MCP cycle passes in **75.00 seconds**, including compilation, eight-case validation, feedback, validated-only memory with zero wins, export, session cleanup and independent reopen. It checks preservation of the case indices, full assessments and rendering configuration. Both CyUI verdict panels were opened and visually inspected with all eight rows and warmup settings visible. Earlier surface and HDR/tonemapper exports remain verifiable.

The local [qualification report](../../data/reports/quest-post-process-temporal/VALIDATION.md) and `qualification.json` retain exact hardware, discrepancies and timing dispersion. No speedup is claimed: 119/128 pixel and 117/128 vertex capture series exceed 20% CV, and the measured intervals include the rest of the capture pipeline.
