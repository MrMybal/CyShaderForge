# Cooked mobile post-process qualification


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/hdr) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/hdr)

Post-process Materials use their own shader family and renderer context. The Android contribution validator can compile a captured `FPostProcessMaterialPS` or `FPostProcessMaterialVS`, preserve its resource bindings, and substitute its native code in a development qualification APK. The controlled fixture uses `/Game/CysfScene/M_PostProcess_RGB.M_PostProcess_RGB` in `/Game/CysfScene/ScenePostProcessRGB`.

The earlier surface/lit Quest APKs use Mobile HDR off. Their BasePass proofs do not qualify mobile post-process execution. Prepare a distinct private HDR host and build its own APK. Keep the earlier projects, APKs and captures as evidence for their original configurations.

## Prepare the HDR host and fixture

Use a licensed source engine with the compiler-capture and optional cooked-library runtime hooks described in [UNREAL_ANDROID_MATERIAL.md](UNREAL_ANDROID_MATERIAL.md). The verified engine family for this development workflow is UE 5.5.4; other native versions need their own builds and qualification.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealSource/UE5.5'
& $py integrations/unreal/prepare_host.py --engine $engine `
    --destination data/my-hdr-host --harness --minimal --android --mobile-hdr --xr
$hostProject = "$PWD/data/my-hdr-host/ShaderForgeHost.uproject"

& "$engine/Engine/Build/BatchFiles/Build.bat" `
    "-Target=ShaderForgeHostEditor Win64 Development -Project=$hostProject" `
    '-Target=ShaderCompileWorker Win64 Development' -gather -WaitMutex

& $py app/cysf.py unreal-scene-fixture --kind post_process --engine $engine `
    --host-project $hostProject --destination data/my-post-process-scene
& $py app/cysf.py unreal-scene-fixture --kind post_process_uv --engine $engine `
    --host-project $hostProject --destination data/my-post-process-uv-scene

& $py app/cysf.py unreal-android-package --engine $engine --host-project $hostProject `
    --maps /Game/CysfScene/ScenePostProcessRGB /Game/CysfScene/ScenePostProcessUV `
    --destination data/my-hdr-package
```

`--mobile-hdr` is an Android host-preparation option. It writes `r.MobileHDR=True` and `vr.MobileMultiView=False`; it does not change an installed engine or another host. The profile is retained in `host-preparation.json`. The optional OpenXR plugins in this example provide the hands-compatible Quest host; individual scene trials request XR separately. Enabling a plugin does not prove an active XR session or qualify HDR/stereo combinations.

The fixture samples `PostProcessInput0`, explicitly masks RGB, and multiplies it by a declared color parameter. Its material location is before depth of field. Fixture/package operations reject Material compilation failures and invalid shader maps instead of accepting a default-material fallback. The host contains a controlled surface background and a post-process volume with the target blendable.

## Require and retain the rendering context

[android-post-process-plan.v1.json](../../examples/unreal/android-post-process-plan.v1.json) supplies four cameras and:

```json
"rendering": {
  "mobile_hdr": true,
  "post_processing": true,
  "tone_mapper": false
}
```

This optional block extends [AndroidScenePlan v1](UNREAL_ANDROID_SCENARIOS.md). All three fields are booleans and required together. Mobile HDR is an expectation of the cooked renderer configuration; it cannot be enabled by a trial flag. The native harness refuses a mismatched profile. The other two fields select the SceneCapture show flags.

An optional integer `backbuffer_dither_bits` from 0 through 32 controls `r.BackbufferQuantizationDitheringOverride` for the isolated qualification process. Zero selects the engine's automatic amplitude; positive values select its dither amplitude of `1 / (2^bits - 1)`. Omitting it leaves the process setting unchanged. The effective integer is retained in `rendering_configuration` and compared with the request before a proof can be accepted. A missing or mismatched setting cannot qualify the requested profile. This changes dither amplitude, not the precision or format of the BGRA8 render target. No project, engine or device configuration is saved. The setting is applied before warmup and retained frame samples.

Native receipts retain `rendering_configuration`: Mobile HDR, post-processing and tonemapper flags, mobile shading path, mobile multiview CVar, feature level and capture source. New captures also retain `persistent_view_state` and `capture_show_flags` for anti-aliasing, temporal AA, motion blur and eye adaptation. Independent verification requires the explicit plan settings to match and requires the same rendering configuration across original/candidate/probe/restored roles. An older APK that omits the requested profile cannot validate it. The scene configuration in transformation memory also retains these settings.

Readbacks remain BGRA8 `FinalColorLDR`, after the relevant rendering passes. Matching these camera outputs does not demonstrate equality of every intermediate HDR buffer. The flags and shader residency are context; a deliberately different probe visible in every view is still required to demonstrate contribution.

The native capture retains a view state before its component is registered. Unreal's `UMaterialInterface::OverrideBlendableSettings` requires `View.State` to create reusable post-process material instances. Without it, a shader can be resident and created by the RHI while the capture omits its blendable. The visible probe must detect this missing contribution; shader creation alone cannot qualify it.

The separate [tonemapper plan](../../examples/unreal/android-post-process-tonemapper-plan.v1.json) declares HDR/post-processing/filmic tonemapper enabled and `backbuffer_dither_bits: 32`. Pass it with `--scene-plan` to both the `--prepare-only` and `--resume` commands below, using distinct qualification directories. This explicit rendering context belongs to its own evidence and transformation-memory configuration; it does not qualify the engine-default dither profile.

Unreal's component registration updates show flags. The harness applies the declared show flags after registration and disables temporal AA, anti-aliasing, motion blur and eye adaptation. The original bundled post-process plan also disables the filmic tonemapper, which avoids its temporal quantization dithering in that controlled comparison. The separate tonemapper-enabled plan declares its own dither amplitude. Both are explicit rendering conditions, with unchanged numerical tolerances, and require independent stable, visibly exercised qualification.

## Compile and execute the controls

Capture and compile before asking the headset wearer to wait:

```powershell
$env:PYTHONPATH = 'app'
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_HDR_APK --kind post_process --stage pixel `
    --destination data/my-post-process-pixel --prepare-only
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_HDR_APK --kind post_process_uv --stage vertex `
    --destination data/my-post-process-vertex --prepare-only

# With the headset awake, use the same configuration and directory:
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_HDR_APK --kind post_process --stage pixel `
    --destination data/my-post-process-pixel --resume
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_HDR_APK --kind post_process_uv --stage vertex `
    --destination data/my-post-process-vertex --resume
```

The post-process profile selects an empty vertex-factory name and the bundled HDR camera plan by default. For vertex qualification, first create `unreal-scene-fixture --kind post_process_uv` and cook `/Game/CysfScene/ScenePostProcessUV` into its own archived APK. That material, `M_PostProcess_UV`, feeds vertex-interpolated UVs into `PostProcessInput0` sampling. Use `--kind post_process_uv --stage vertex` to select its `FPostProcessMaterialVS`. The controls change consumed UVs while preserving full-screen coverage; moving only a fullscreen boundary could leave intermediate pixels unwritten and is not used as this demonstration's probe. `--shader-type`, `--permutation`, `--scene-plan` and an existing audited `--capture` directory can select an exact context. Ambiguous selections fail before execution.

Controls must compile with the original resource ABI and distinct native hashes. The correct pixel control assumes nonnegative screen X in the declared viewports. The correct vertex control assumes the controlled fullscreen input vertices have X ≥ −16. The other controls deliberately scale color or shift the consumed UVs. They are test controls, not optimizations. Failed compiles, output rejections, incomplete trials and coverage failures remain traceable.

Agents use the existing `op_unreal_android_scene_validate` MCP operation or SDK `unreal_android_scene_validate`, with `map`, exact Material object path, compiled candidate/probe, APK and parsed `scene_plan`. The CLI command is `unreal-android-scene-validate`. CyUI's **Quest / XR** tab accepts the same plan and shows the actual rendering flags in its proof panel. See the [Material contract](UNREAL_ANDROID_MATERIAL.md) for full parameters and export behavior.

No correctness result authorizes a production cook override or demonstrates a game performance gain. Device/version/scene-specific execution results must be reported separately from the supported commands and contracts.

## Executed contribution checks

On 2026-11-06, **UE 5.5.4 / Quest 3 / Adreno 740 / Android 14 API 34 / Vulkan 1.3.295**, driver `810c66ceb7 / Idb4ff819d7`, the two controlled paths passed:

| Stage | Material and shader, permutation 0 | Correct result | Incorrect result | Probe changed pixels in each view |
|---|---|---|---|---|
| Pixel | `M_PostProcess_RGB`, `FPostProcessMaterialPS` | Passed, maximum channel error 0 | Rejected outputs | 808, 1810, 822, 1276 |
| Vertex | `M_PostProcess_UV`, `FPostProcessMaterialVS` | Passed, maximum channel error 0 | Rejected outputs | 1288, 2891, 1310, 2029 |

Both stages use an empty vertex-factory name and `SF_VULKAN_ES31_ANDROID`. Correct controls have distinct native binaries and unchanged resource bindings. Both reference/repeat probe counts match in each view; references repeated and restored without failed channels at the unchanged one-unit tolerance. The rendering settings are those declared above: Mobile HDR/post-processing enabled, filmic tonemapper disabled, persistent view state, no AA/temporal AA/motion blur/eye adaptation. The native content hash can have aliases in the cooked library; substitution is scoped to that hash, not to a single draw call.

The single final Development APK SHA256 is `d7341317abd735e601dd4678c09699080249ea62d8929469e710c4fefb3a98ae`; `libUnreal.so` SHA256 is `115c9d1bbe81739e2ea72582b6d753ecef645639272a29164dfc328849a1f3fe`. Private qualification directories are `data/unreal-quest/post-process-flags-pixel/` and `post-process-flags-vertex/`; each retains exact compile inputs/options/native hashes, four-role readbacks, GPU intervals, errors, history, memory and an independently reopenable export. Generated licensed engine captures/APKs are ignored by Git.

The software regression passes **426 CPU/transport tests**; the final focused run passes **38 contract checks**. A real MCP post-process vertex cycle passes in 79.48 seconds: native compilation, four-role Quest validation, prompt feedback, transformation memory with zero wins, export, session cleanup and independent reopen. It also checks the effective rendering flags and their retention in memory/export. Both CyUI verdict panels were opened and visually inspected against the retained proofs. Earlier inconclusive attempts remain preserved: absent view state left probes invisible, and registration resetting flags produced unstable captures. Neither attempt was accepted or relabeled as a gain.

The local [qualification report](../../data/reports/quest-post-process/VALIDATION.md) and `qualification.json` retain exact identities and timing dispersion. The commands above reproduce this workflow; generated evidence is not shipped in the source repository.

## Additional filmic tonemapper profile

On the same UE 5.5.4 / Quest 3 / Adreno 740 configuration, the separate plan with the filmic tonemapper enabled and `backbuffer_dither_bits: 32` also passes:

| Stage | Correct result | Incorrect result | Probe changed pixels in each view |
|---|---|---|---|
| Pixel, `M_PostProcess_RGB` | Passed, maximum BGRA8 channel error 0 | Rejected outputs | 808, 1803, 808, 1276 |
| Vertex, `M_PostProcess_UV` | Passed, maximum BGRA8 channel error 0 | Rejected outputs | 1297, 2904, 1297, 2039 |

Each probe count is identical across reference/repeat captures. Both paths restore stable originals and retain their distinct native correct/wrong/probe binaries with the original resource bindings. The APK SHA256 is `af75487481d537480cd5551ac8d15049072827e84eec8083658e18c530e98c82`; `libUnreal.so` SHA256 is `73817462208b7c5fd08b87a43662a6d525f0b055dbc4d80765f93e5155fe0a0d`. Evidence is in `data/unreal-quest/post-process-tonemapper-pixel/` and `post-process-tonemapper-vertex/`.

The original automatic-dither baseline had an unstable first view and remains preserved in `data/unreal-quest/post-process-tonemapper-baseline/`. This successful explicit-amplitude profile does not qualify automatic dithering, other blendable locations/inputs, stereo/XR or other engine/GPU configurations. The regression passes 440 software tests, with 12 opt-in tests skipped and 89 hardware tests deselected. CyUI displays the effective amplitude setting alongside the profile and the four-view verdicts.

The real MCP cycle passes in 139.84 seconds, including compilation, four-role GPU validation, prompt feedback, validated-only memory with zero wins, export, session cleanup and reopen. Its assertions check the requested dither setting in the actual receipt and its retention in memory/export. A fresh process then returns to `backbuffer_dither_bits: 0` and passes the original no-filmic-tonemapper reference plan, confirming that the override did not persist.

The separate local [tonemapper qualification report](../../data/reports/quest-post-process-tonemapper/VALIDATION.md) retains exact native hashes, wrong-output discrepancies, raw GPU timing dispersion and verified export locations. No performance gain is claimed; the GPU intervals include the rest of the capture pipeline and most series are unstable at a 20% CV threshold.

The [temporal replay extension](UNREAL_ANDROID_TEMPORAL.md) adds optional per-case sequence indices for comparing the engine's automatic-dither profile. Its native build and hardware qualification are separate from the explicit-amplitude results above.
