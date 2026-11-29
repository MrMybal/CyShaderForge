# Cooked mobile Material contribution checks


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/material) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/material)

CyShaderForge can validate a selected **Material or Mesh Material vertex/pixel shader** in a cooked Android scene. The controlled mobile BasePass pixel and vertex paths have run on **UE 5.5.4 / Quest 3 / Adreno 740 / Vulkan ES3.1**. Each path accepted a distinct correct native shader, rejected a deliberately incorrect shader, demonstrated a visible coverage probe in the declared views, and restored the original image. The surface fixture uses the original three-view proof; the subsequent lit Material qualification uses a [portable four-camera plan](UNREAL_ANDROID_SCENARIOS.md). This is a correctness qualification; no optimization or whole-game speedup is claimed.

The operation is `unreal_android_scene_validate` in the CyToolsCore SDK, `op_unreal_android_scene_validate` over MCP, `unreal-android-scene-validate` in the CLI, and **Validate a cooked Material shader** in the CyUI **Quest / XR** tab.

## One APK, isolated shader trials

A development harness loads the proposed native shader when the cooked shader library creates an RHI shader with the exact original content hash. The replacement exists only in that process. All four roles use the same APK:

1. Original shader and scene, with reference and repeat captures.
2. Compiled candidate, with reference and repeat captures.
3. Independently compiled coverage probe that visibly changes every view.
4. Original shader again, with reference and repeat captures.

This avoids cooking and installing another APK for each proposal. An already installed APK is reused only after its device-side SHA256 matches the selected local APK. The application runs in isolated processes; cancellation stops only the qualification package and removes its unique trial output directory.

The optional runtime hook is separate from the compiler/cook extension. It grants **no production cook authorization**. Overrides without attached evidence (`validation_only`) can be installed and cooked directly for testing. An Installed Build without this hook cannot perform these runtime substitutions. The Global compute APK qualification uses its own operation and proof.

## Prepare a source-built qualification host

Start with the compiler-capture extension and a licensed source engine as described in [UNREAL_SOURCE_BUILD.md](UNREAL_SOURCE_BUILD.md). Generate and review the optional additional patch before applying it to your private engine:

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealSource/UE5.5'
& $py integrations/unreal/generate_runtime_patch.py --engine $engine `
    --destination data/patches/runtime-library.patch
git -C $engine apply --check "$PWD/data/patches/runtime-library.patch"
git -C $engine apply "$PWD/data/patches/runtime-library.patch"
```

Generation leaves the engine unchanged and refuses changed anchors or an already applied patch. The generator recognizes UE 5.5–5.8; only **5.5.4** has been built and executed with this runtime hook. Other versions require their own native build and device tests.

The runtime-library source is selected by engine version: `RenderCore/Private/ShaderCodeLibrary.cpp` for 5.5–5.7 and `RenderCore/Private/ShaderLibrary/ShaderMapResourceSharedCode.cpp` for 5.8. A missing source file produces an explicit layout error. Both generators have been checked against the local 5.5–5.8 source trees; this checks patch applicability, not runtime execution on those versions.

Prepare the private Android host, create its controlled surface scene, then build/cook the APK. Keep the fixture command's normal Windows Editor prerequisites:

```powershell
& $py integrations/unreal/prepare_host.py --engine $engine `
    --destination data/mobile-host --harness --minimal --android --xr
$hostProject = "$PWD/data/mobile-host/ShaderForgeHost.uproject"
& "$engine/Engine/Build/BatchFiles/Build.bat" `
    "-Target=ShaderForgeHostEditor Win64 Development -Project=$hostProject" `
    '-Target=ShaderCompileWorker Win64 Development' -WaitMutex
& $py app/cysf.py unreal-scene-fixture --kind surface --engine $engine `
    --host-project $hostProject --destination data/mobile-surface-scene
& $py app/cysf.py unreal-android-package --engine $engine `
    --host-project $hostProject --maps /Game/CysfScene/Scene `
    --destination data/mobile-package
```

Rebuild both Editor and Android native code after adding the engine hook. Do not use `--skip-build` for that rebuild. Capture compiler jobs after the final Editor build so compiler DLL identities match the capture. Keep the immutable APK path returned by packaging. See [UNREAL_ANDROID.md](UNREAL_ANDROID.md) for SDK/NDK/JDK, embedded cooked data and OpenXR setup.

## Validate an agent proposal

Capture the Android cook with `unreal-cook --target-platform Android_ASTC`, import the exact Material job with `unreal-import`, then compile complete HLSL proposals with `unreal-propose`. Compile both the candidate and a separate visibly different coverage probe with the same captured context. The original, candidate and probe must retain the same resource binding ABI.

```powershell
& $py app/cysf.py unreal-android-scene-validate EXPERIMENT `
    --variant CANDIDATE_ID --probe-variant PROBE_ID --apk ARCHIVED_APK `
    --map /Game/CysfScene/Scene --material /Game/CysfScene/M_Surface.M_Surface
& $py app/cysf.py unreal-export EXPERIMENT data/mobile-material-export
```

Optional flags are `--scene-plan CAMERA_PLAN_JSON`, `--xr`, `--android-device <local-selector>`, `--channel-tolerance 1`, `--probe-min-pixels 16`, and `--worker-timeout 180`. The timeout applies to each of the four application trials. XR requires the headset worn, awake and in an actual focused VR session.

The SDK parameters use `experiment`, `variant`, `probe_variant`, `apk`, `map`, `material`, optional `scene_plan`, `xr`, `channel_tolerance`, `probe_min_pixels`, `android_device`, and `worker_timeout`. MCP wraps these in the usual `parameters` object. Results include `validation.workload_id = unreal_android_material_scene_v1`, the assessment, its relative evidence directory, and the updated experiment report. `unreal-workloads` advertises this operation for eligible mobile compiler captures; a catalog match still needs a real resident shader and a visible probe.

The CyUI panel takes the same APK/map, an experiment, candidate, exact Material object path and an explicitly selected coverage probe. It displays per-view candidate differences and probe coverage. **Open saved proof** accepts a native `android-proof.json`, a Material `assessment.json`, or the operation's saved JSON result.

## Evidence and verdicts

The assessment independently re-reads BGRA8 outputs and checks the saved receipts against native readback metadata. It requires:

- The same APK, engine version, Android device/firmware, GPU/driver, backend, map, actors and resident shader records across roles.
- Exact baseline/candidate/probe source, context, artifact SHA256 and native output identities; a compiled hook and actual replacement events for candidate and probe.
- The original content hash resident on the requested Material object path.
- Stable repeated/restored originals, a stable candidate, and visible probe changes in every view and both repetitions. By default, at least 16 pixels per view must differ beyond the channel tolerance; the legacy 64×64 views contain 4096 pixels each.
- Candidate equivalence in every compared BGRA8 channel, with default absolute tolerance 1.

`passed` means all those checks passed for this scene. `rejected_outputs` means a stable, exercised candidate differed. Missing contribution or unstable references produce `inconclusive`; execution errors remain separate retained attempts. A sleep/deadline failure is not evidence that the shader is incorrect.

Records are appended to `android_scene_validations` in the experiment DAG. Each includes request, assessment, file hashes, four native receipts, readbacks and logs. Exports preserve them and can be reopened after MCP session cleanup. `unreal-prepare` supplies subsequent agents with mobile workload guidance and validation feedback. Transformation memory records `validated_only`, `rejected_host_validation`, or `inconclusive`; this correctness proof adds no measured wins.

The underlying scene runs retain GPU capture/frame samples and instability flags, but the Material assessment sets `benchmarked: false` and `gain_claim: null`. It does not compare performance. Compilation time and ADB transfers remain separate from native GPU intervals.

## Reproduce the correct/wrong controls

After creating and packaging the controlled surface scene:

```powershell
$env:PYTHONPATH = 'app'
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_APK --stage pixel `
    --destination data/material-pixel-qualification
& $py app/scripts/qualify_unreal_android_material.py --engine $engine `
    --host-project $hostProject --apk ARCHIVED_APK --stage vertex `
    --destination data/material-vertex-qualification
```

Each destination must be new. The script captures mobile cook jobs, compiles a distinct correct candidate plus visible/wrong controls, checks both verdicts, exports the experiment and exports the memory dataset. `--capture` can reuse an audited cook directory from the same final compiler build. These controls are not optimization recipes: the pixel guard assumes zero-origin viewports; the vertex guard assumes all fixture vertices remain in front of each camera.

The actual MCP test compiles another correct candidate/probe, validates the scene, checks memory labels, exports, cleans the temporary session, and reopens the export:

```powershell
$env:CYSF_UNREAL_ANDROID_MATERIAL_TEST = '1'
$env:CYSF_UNREAL_ANDROID_MATERIAL_QUALIFICATION = '<absolute-qualification-directory>'
$env:CYSF_UNREAL_ANDROID_APK = '<absolute-archived-apk>'
$env:CYSF_UE_ENGINE = $engine
$env:CYSF_UE_HOST = $hostProject
& $py -m pytest app/tests/test_unreal_android_material_gpu.py -q
```

## Executed scope and remaining work

The development Quest used Android 14/API 34, Adreno 740, Vulkan 1.3.295, driver `810c66ceb7 / Idb4ff819d7`, UE 5.5.4, `SF_VULKAN_ES31_ANDROID`, `FLocalVertexFactory`, permutation 0, `/Game/CysfScene/M_Surface.M_Surface` and `/Game/CysfScene/Scene`.

| Selected path | Distinct correct candidate | Wrong control | Probe changed pixels, views 0/1/2 |
| --- | --- | --- | --- |
| `TMobileBasePassPSFNoLightMapPolicyLOCAL_LIGHTS_DISABLED` | Passed, zero differing channels | Rejected in all views | 808 / 732 / 688 |
| `TMobileBasePassVSFNoLightMapPolicy` | Passed, zero differing channels | Rejected in all views | 1040 / 953 / 900 |

Both repetitions produced the listed probe coverage; restored originals matched. Pixel original/correct native hashes were `FC226A1875F7D0D64F112709112180FD294C59A3` and `F1D5E82B805C0C468AEAF39941BFC62B7C5C5A23`. Local generated evidence is in `data/unreal-quest/material-distinct/`, `data/unreal-quest/material-vertex-first/`, and `data/test-work/material-quest-mcp/`. The detailed local report is `data/reports/quest-mobile-material/VALIDATION.md`.

The hook targets the cooked **shader library** by native content hash. Unreal may deduplicate that hash across jobs/materials, so substitution can affect all users of the same hash in the process. It does not isolate a draw call. Inline shader-map resources and other shader library paths need separate support.

Without an explicit camera plan, the workload keeps three default 64×64 cameras at `(180,0,0)`, `(180,0,50)`, `(180,70,0)`, looking at the origin with FOV 60. [Camera plans](UNREAL_ANDROID_SCENARIOS.md) now support 1–16 named views with explicit transforms/FOV/extents. The subsequent `M_Lit` BasePass pixel/vertex qualification passes a four-view plan, including portrait/landscape extents, on the same device/engine family. Other Materials, lighting/post-process configurations, permutations, vertex factories, Niagara/providers, mobile multiview variations and engine versions need their own representative proofs. A successfully cooked post-process asset or a catalog entry does not establish selected-shader contribution. Production application and representative game performance remain separate qualifications.
