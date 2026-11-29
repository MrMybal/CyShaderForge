# Unreal Android / Meta Quest qualification


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/apk) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/apk)

The runtime harness supports cooked Android Vulkan Global Shader readbacks, repeated scene captures in a real OpenXR session, and [selected mobile Material vertex/pixel contribution checks](UNREAL_ANDROID_MATERIAL.md). Build, installation, execution and validation are available through the CLI, CyToolsCore MCP/SDK and the **Quest / XR** CyUI tab. The core does not link Unreal types.

This is a qualification host. The installer accepts only `org.cyshaderforge.*` ARM64 Development APKs with embedded cooked data. It does not modify another installed game. A shader capture still needs its resources, passes and representative scene to become an executable workload.

## Prepare and build

Use your licensed Unreal source/installation and a compiled Windows Editor. The verified environment is **UE 5.5.4, Android SDK 34, NDK 25.1.8937393 and JDK 17**. Other engine/SDK combinations need their own qualification; Windows plugin builds on 5.6–5.8 are separate evidence.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py integrations/unreal/prepare_host.py --engine C:/UnrealSource/UE5.5 `
    --destination data/my-quest-host --harness --minimal --android --xr
```

Populate this private host with the controlled scene fixtures using the existing Unreal scene workflow, or copy your own representative cooked map and its dependencies into it. Preparation alone does not create scene assets. The controlled examples use `/Game/CysfScene/Scene`. Keep source-engine compiler hooks enabled when capturing exact cook jobs; see [UNREAL_SOURCE_BUILD.md](UNREAL_SOURCE_BUILD.md).

```powershell
& $py app/cysf.py unreal-android-package --engine C:/UnrealSource/UE5.5 `
    --host-project data/my-quest-host/ShaderForgeHost.uproject `
    --maps /Game/CysfScene/Scene --destination data/my-quest-package
```

The operation builds the Android game and Windows Editor, cooks ASTC maps, stages, packages and hashes the APK. It builds UnrealPak if absent. `--skip-build` is intended for an already built host; source changes to C++ still require a build. The PowerShell entry point is `integrations/unreal/build_android.ps1`. The engine's default staging directory is required on UE 5.5: overriding it can produce an APK without `assets/main.obb.png`. Both packaging and installation check for embedded data.

Android packaging also requires the compiled CyShaderForge RenderCore hooks and the current Editor plugin. The script forwards `-CysfAuditDir` and `-CysfFreshShaderKey` through UAT's `-AdditionalCookerOptions`; passing these switches to UAT alone does not forward them to the cooker. The audit directory is inside the new package destination. `cook-audit.json` retains the session, applied/rejected/unapplied overrides, per-rule and Material replacement counts, and hashes of the retained audit files. `package.json` binds this audit to the APK with separate SHA-256 hashes. A missing audit, unavailable preprocessing hook, missing final status or malformed rule count prevents a successful package receipt. A rule applied to zero jobs remains zero; an unavailable rules report remains unknown. This is compilation evidence, not proof of shader execution or a performance gain.

Direct PowerShell calls accept `-Python <python.exe>` for the CyShaderForge environment; SDK calls pass their own Python interpreter. Paths containing spaces are covered by tests under both Windows PowerShell 5.1 and PowerShell 7.

The generated `CyShaderForgeQuest` device profile explicitly enables Vulkan ES3.1 and timestamp queries. `-DeviceProfile=CyShaderForgeQuest` is recorded in the launch log. The profile is part of the test configuration, not a recommendation to change a game's shipping settings. The hands-compatible manifest and OpenXRHandTracking plugin allow the unattended harness to start without controller input; a system dialog may still need attention on the headset.

Default host preparation keeps Mobile HDR off for the surface/lit qualification. A separate host prepared with `--android --mobile-hdr` enables the [post-process profile](UNREAL_ANDROID_POST_PROCESS.md), with its own APK/cook contexts. Plans can require exact HDR/post-processing/tonemapper settings; a runtime flag cannot convert an LDR cook into an HDR one.

Packaging fails when the cook reports a failed Material compilation or an invalid shader map. A successful UAT exit code with fallback materials is insufficient to qualify the requested scene. Keep post-process inputs type-correct; the current controlled fixture is `ScenePostProcessRGB`, with an explicit RGB mask. Mobile HDR and render-path restrictions still determine whether a post-process pass is actually used.

## Execute and verify

Enable developer mode and authorize USB debugging. With multiple authorized devices, pass `--android-device <local-selector>`. Only its SHA256 appears in the report.

```powershell
& $py app/cysf.py unreal-android-run <archived-apk-path> `
    --mode compute --destination data/quest-global-proof

& $py app/cysf.py unreal-android-run <archived-apk-path> `
    --mode scene --map /Game/CysfScene/Scene --xr --destination data/quest-scene-proof
```

Compute mode compares seven sizes (0, 1, 63, 64, 65, 257, 4097) and 64 guard elements per case against an independent uint32 CPU oracle. `--expected-output-hash` optionally requires an exact native Unreal compiled shader identity. Compute mode does not benchmark the shader.

Scene mode warms up 120 frames and records CPU frame deltas and available RHI GPU frame times on the final 60. It renders three fixed 64×64 cameras twice, with three capture warmups and seven GPU timestamp intervals per view. Raw BGRA8 readbacks are compared with a one-unit channel tolerance. Empty/constant images fail. SceneCapture clear/submission belongs to the measured interval; CPU readback and ADB are outside it. XR validation requires stereo rendering, a connected HMD and actual VR focus. The headset must be worn and awake; no sensor state is spoofed.

`android-proof.json` retains APK/native-library hashes, shader identity or resident material shader hashes, map/actors, engine build, GPU/driver, Android/SoC/firmware, battery/thermal observations, raw samples, dispersion and verdict. `readbacks/`, `application.log`, `launch.log` and `checksums.json` retain reviewable evidence. Unresolved cooked shader type names are explicitly marked; their native output hashes are retained. Unsupported timings remain inconclusive instead of becoming zero-cost executions.

`passed` means the stated correctness checks passed. `benchmarked` means positive GPU samples were obtained. Each output's `statistics.unstable` is a separate result. Effective clocks, thermal policy, background applications and compositor load are not controlled. These samples do not demonstrate a game speedup.

## Compile and validate a transformation

`unreal-cook --target-platform Android_ASTC` captures mobile compiler contexts with the source-engine hook. Import the selected job with `unreal-import`, prepare it for the agent with `unreal-prepare`, and compile complete proposed HLSL with `unreal-propose`. The Android controlled workload accepts `FCysfRuntimeProbeCS` / `SF_VULKAN_ES31_ANDROID`.

Cook original and candidate APKs from the same native harness. Then:

```powershell
& $py app/cysf.py unreal-android-validate <experiment> --variant <variant-id> `
    --baseline-apk <original-apk> --candidate-apk <candidate-apk>
& $py app/cysf.py unreal-export <experiment> data/quest-validated-export
```

Validation runs both APKs, checks the exact compiled output hashes, the native harness hash, resource ABI, engine and hardware identity, then retains readbacks in the experiment DAG. Incorrect outputs are stored as `rejected_outputs`. Errors and incomplete attempts remain traceable. Exported experiments can be inspected after the original MCP session is cleaned up. Android validation feedback is included in subsequent agent prompts. Transformation memory records `validated_only` or `rejected_host_validation`; correctness alone never increases its measured-win score.

This Android proof is separate from the existing Windows host/cook authorization. It does not promote arbitrary mobile Material overrides to production. The separate [Material scene validator](UNREAL_ANDROID_MATERIAL.md) supplies selected-shader contribution checks using one APK, process-local RHI substitution, a visible coverage probe and repeated/restored references. Its controlled BasePass vertex/pixel paths have passed on the development Quest. The repeated scene operation by itself does not supply that proof.

## Reproduce the complete controlled roundtrip

With the private host and scene already built:

```powershell
$env:PYTHONPATH = 'app'
& $py app/scripts/qualify_unreal_android.py --engine C:/UnrealSource/UE5.5 `
    --host-project data/my-quest-host/ShaderForgeHost.uproject `
    --destination data/quest-roundtrip --skip-build
```

The script captures and compiles the original, a groupshared transformation and a deliberately wrong constant; builds three APKs; validates the correct one and rejects the wrong one; and exports the experiment. Only the generated private host's controlled `.usf` is temporarily changed. Source patches are retained and restoration checks for concurrent edits. It makes no timing claim.

The actual MCP transport test additionally compiles a proposal, validates the cooked APKs, records memory, exports, cleans the original session and reopens the exported history:

```powershell
$env:CYSF_UNREAL_ANDROID_TEST = '1'
$env:CYSF_UNREAL_ANDROID_QUALIFICATION = '<absolute-quest-roundtrip-directory>'
$env:CYSF_UE_ENGINE = 'C:/UnrealSource/UE5.5'
$env:CYSF_UE_HOST = '<absolute-private-host-uproject>'
& $py -m pytest app/tests/test_unreal_android_gpu.py -q
```

## Verified scope on the development Quest

On **Quest 3 / Adreno 740 / Android 14 / Vulkan 1.3.295**, driver `810c66ceb7 / Idb4ff819d7`, UE 5.5.4:

- Original and distinct correct Global Shader passed all seven CPU-oracle sizes and guards; the distinct incorrect shader was rejected.
- Captured original hash `7EAF4F645E5860D8C65CF655B386E131BEA57BBD` matched the shader executed by the cooked APK. Correct and wrong variants had separate hashes `46CC9FB8ABFDC780A5384E84E8ACB1600476FE62` and `599DB46529996B93422F52062501D4F807D05FC7`.
- Three cooked scene views repeated without differing channels. OpenXR and VR focus were confirmed. All 42 capture GPU intervals were positive and all 60 retained frames had RHI GPU timings. Five of six capture series exceeded the configured 20% CV threshold; no performance improvement is claimed.
- Real MCP compilation/validation, memory labels, export, cleanup and reopen passed.
- The controlled cooked mobile BasePass Material pixel and vertex paths each accepted a distinct correct native shader, rejected a wrong shader and exercised a visible probe in all three views. A real Material MCP cycle also passed compilation, contribution validation, memory, export, cleanup and reopen. See [the Material workflow](UNREAL_ANDROID_MATERIAL.md) for exact scope and reproduction.
- The final multi-map APK also cooked surface, lit and corrected RGB post-process assets without Material fallback. `SceneLit` was executed in non-XR mode: three repeated views passed with positive GPU samples and 14 resident shader records. This is not a mobile post-process contribution proof.
- A subsequent distinct [Mobile HDR post-process qualification](UNREAL_ANDROID_POST_PROCESS.md) exercises `M_PostProcess_RGB` pixel and `M_PostProcess_UV` vertex shaders in four views: distinct correct binaries accepted, incorrect binaries rejected, visible probes and stable restored references. That non-XR APK declares HDR/post-processing on, filmic tonemapper off and effective capture flags. Its scope is separate from the earlier LDR and OpenXR proofs.

Local evidence is in `data/unreal-quest/roundtrip-first/`, `data/unreal-quest/scene-xr-awake/`, `data/test-work/unreal-quest-mcp-final/`, `data/unreal-quest/material-distinct/`, and `data/unreal-quest/material-vertex-first/`. These generated outputs are ignored by Git. The commands reproduce the workflow; results remain specific to the named device, engine and fixtures. Broader mobile Material/permutation/provider coverage and representative whole-game comparisons remain separate work.


For multiple prepared Material shaders, use the [Quest campaign workflow](UNREAL_ANDROID_CAMPAIGNS.md): snapshot compiled binaries/APKs/plans once, then run and resume the explicit rows sequentially through CLI, MCP/SDK or the CyUI **Campagnes Quest** tab. Earlier evidence requires an explicit validation ID and remains labelled as retained.

The [declared compute-buffer workflow](UNREAL_ANDROID_BUFFERS.md) adds `FCysfBufferProbeCS`, explicit uint32 input/scalar plans and three original/candidate/restored trials in one APK. `unreal_android_buffer_validate` and campaign `kind: buffer_compute` verify exact outputs and 64 guards; the legacy two-APK compute path remains available. Both use the same CLI, CyToolsCore MCP/SDK and CyUI frontend, with distinct workload/configuration identities and no performance claim.

The [compute-texture workflow](UNREAL_ANDROID_TEXTURES.md) adds `FCysfTextureProbeCS`, complete R32_UINT mip chains, explicit mip indices, two-dimensional dispatch and guarded buffer output. It uses `unreal_android_texture_validate`, `mode: texture` for a low-level trial, and campaign `kind: texture_compute`. The declared plan is shared across CLI, CyToolsCore MCP/SDK and CyUI; filtering, floating point and arbitrary Unreal texture ABIs require further workloads.
