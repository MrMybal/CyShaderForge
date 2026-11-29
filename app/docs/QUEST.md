# Android / Meta Quest Vulkan runner


[Current user manual · English](../../Documentation/Documentation.html#/en/quest/connect) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/quest/connect)

The Windows host can compile HLSL with DXC and execute its SPIR-V on an authorized Android ARM64 device through ADB. The same CLI, CyToolsCore MCP/SDK, experiment history, transformation memory, validation and export code are used. The desktop interface uses CyUI and has an **Execution target → Android / Meta Quest (ADB)** selector.

The standalone runner supports compute and offscreen raster pipelines, plus inline RayQuery on devices exposing the required features. It runs under the Android shell. A separate [Unreal Android/XR harness](UNREAL_ANDROID.md) builds and executes cooked qualification APKs. Neither path replaces shaders in another installed game. A GPU feature flag alone does not qualify a workload.

## Build

First run the normal Windows setup to obtain the pinned dependencies and SPIR-V DXC. Install Android platform-tools, an Android NDK, Ninja and CMake >= 3.24. Visual Studio's bundled CMake can be used with the Ninja from an Android SDK CMake package.

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1
# Optional explicit paths:
# ... -Sdk C:/Android/Sdk -Ndk C:/Android/Sdk/ndk/27.2.12479018 -CMake C:/Tools/cmake/bin/cmake.exe
```

SDK discovery uses `ANDROID_HOME`, `ANDROID_SDK_ROOT`, then the Windows local Android SDK directory. The script selects an installed NDK; it does not install or change SDK packages. The current build uses `arm64-v8a`, minimum Android API 29, Release, and static libc++. It produces `runtime/android-arm64/cysf-vulkan-worker` and a build receipt containing the NDK revision, CMake version and executable SHA256. No Windows Vulkan loader is needed for Android execution.

`CYSF_ANDROID_WORKER` can select another ARM64 ELF executable. A neighboring `build-receipt.json`, if present, must match its SHA256. `CYSF_ADB` can select platform-tools ADB. Otherwise ADB is discovered through PATH or the Android SDK. DXC remains on the Windows host.

## Connect and run

Enable developer mode and USB debugging on the headset, connect it and accept the debugging authorization on the headset. Check `adb devices` locally. CyShaderForge auto-selects only when exactly one authorized device is attached. With multiple devices, pass `--android-device <selector>` or the demo's `-AndroidDevice` parameter. Reports hash this selector instead of recording the raw serial.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py devices --backend vulkan --execution-target android
& $py app/cysf.py capabilities --backend vulkan --execution-target android
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

The demonstration compiles and validates the original integer stencil against independent expected files on nine cases, including partial thread groups and large buffers. It checks a correct candidate, rejects a deliberately incorrect candidate, performs alternating GPU comparisons and exports the validated candidate and resumable experiment under `data/reports/`.

Individual operations:

```powershell
& $py app/cysf.py run app/demo/project.vulkan.cysf.json --execution-target android `
    --conditions 'Quest connected by USB; XR load and clocks uncontrolled'
# Use the returned experiment path:
& $py app/cysf.py candidate <experiment> app/demo/variants/unrolled.hlsl --execution-target android
& $py app/cysf.py export <experiment> <new-export-directory>
```

Keep `--execution-target android` on compile, run, candidate and optimize operations. `backend: vulkan` in the project chooses the API; the execution target chooses the host. This preserves the existing project schemas and permits equivalent fixtures on PC and Android in separate experiments. There is no automatic fallback to the PC GPU. A saved Android experiment cannot be resumed as a desktop experiment or with a different device, firmware, compiler, worker or implementation identity.

For MCP/SDK, the `devices`, `capabilities`, `compile`, `run`, `candidate`, `propose` and `optimize` parameter objects accept:

```json
{"backend":"vulkan", "execution_target":"android", "android_device":"", "adapter":0}
```

`prepare`, `inspect`, `select` and `export` read the saved experiment and need no device selector. An agent can prepare a transformation, submit complete HLSL with `propose`, inspect rejection reasons, and export before CyToolsCore session cleanup. No LLM API provider is required for that workflow.

Compute sequences reuse shared GPU resources and preserve total/per-pass timestamp samples. Textures, descriptor arrays and buffers use the existing v2 project resource contract and device feature checks. Arbitrary Unreal captures do not become executable fixtures automatically; resources, permutations and scene/pass state still need a representative host adapter.

## Measurement evidence and process lifetime

Each benchmark retains native GPU timestamps, raw samples, warmups, repetitions, paired order and stability decisions. Query availability, timestamp period and valid-bit wrap are checked by the shared Vulkan runner. Pipeline creation, host upload/readback and output reset are separate from timed dispatches. `transport` records ADB upload, process/execution wall time and pull time separately; ADB time is never presented as GPU execution time.

Stable environment metadata contains GPU model/vendor/device/UUID, Vulkan and driver versions, Android model/SoC/ABI/API/firmware fingerprint, hashed ADB selector, worker/build identity, host DXC version/hash/options and host platform. Dynamic `execution_conditions` are captured before/after each validation or benchmark: battery level, power connection, battery temperature, thermal status and requested Oculus performance levels when exposed. Battery temperature is not GPU die temperature. Unavailable fields stay empty/null; effective clocks, power and XR compositor load are not controlled. Use representative conditions and repeat on each target headset before interpreting improvements.

The transport verifies the deployed executable hash. Every trial has a unique `/data/local/tmp/cysf-run-<UUID>` directory, declared input/output paths, a device-side execution deadline and an isolated host bridge process. Cancellation stops the bridge and checks that the remote PID's command line contains the exact owned run directory before terminating it. Normal completion, error and cancellation remove that run directory. A disconnected or terminated host cannot guarantee cleanup; the device-side deadline still bounds a live trial when Android's timeout process remains available. The content-addressed worker directory is retained as a cache. No other apps or runs are stopped.

Input/shader files are limited to 512 MiB each; the CyToolsCore worker timeout also bounds preparation and transfer. Start with small fixtures and increase the timeout for legitimate larger transfers. No thermal policy or clock setting is modified.

## Reproduce the qualification

```powershell
$env:CYSF_ANDROID_TEST = '1'
& $py -m pytest app/tests/test_android_gpu.py -q
# Optional when multiple devices are attached:
# $env:CYSF_ANDROID_DEVICE = '<local-selector>'
```

The tests exercise actual MCP stdio and export/cleanup/resume, plus remote process cancellation and a device deadline on a native sleep process with an owned command-line identity. They do not inject a GPU hang. CPU-only transport tests use synthetic responses and do not qualify hardware. Windows ADB transfers use a short staging path when experiment paths exceed platform-tools' path length limit.

Observed first device: **Meta Quest 3, Android 14/API 34, Qualcomm SXR2230P, Adreno 740, Vulkan 1.3.295**, driver build `810c66ceb7 / Idb4ff819d7`, timestamp period approximately 52.0833 ns with 48 valid bits. The complete stencil CLI demonstration passed nine cases for both original and correct variant and rejected all nine incorrect cases. Its export retained 18 benchmark measurement files. This is evidence for the stated device/fixtures, not every Snapdragon/Quest model or a whole-game performance gain.

The subsequent actual MCP qualification passed all four workload cycles below. Every cycle compiled the original and correct/incorrect proposals, checked declared CPU-oracle fixtures, retained GPU timestamp samples, exported, deleted the original MCP workspace, resumed the exported experiment, evaluated another correct proposal and exported again.

| Workload | Correctness cases per variant | Extra timing evidence |
| --- | --- | --- |
| Scalar integer stencil | 9 | Two benchmark sizes |
| Three-pass buffer sequence | 4 | Total and three individual pass sample sets |
| Three-pass texture sequence | 4 | Total and three individual pass sample sets |
| Texture descriptor arrays | 4 | Selected descriptor inputs and two output images |

MCP qualification uses two warmups, seven samples and two alternating rounds; the CLI stencil demonstration uses ten warmups, 31 samples and four rounds. These are workflow tests with uncontrolled effective clocks and compositor load. No game/XR speedup is claimed. Correct sequence/descriptor candidates were retained as intermediate variants when they did not meet every configured performance threshold.

Local evidence from development is retained in `data/reports/quest-first-complete/`, `data/test-work/quest-mcp-second/` and their qualification/measurement JSON files. The early FIFO/process-name test failures remain in the original log; the corrected remote-deadline and CyToolsCore cancellation tests passed separately. `data/test-work/quest-current-final/` checks the final transport/build directly, including host compilation, oracle comparison and real GPU samples. Generated evidence is ignored by Git; the commands above reproduce it on another device.

The final CPU/transport regression passes **375 tests**; two Windows Vulkan scalar tests also pass after rebuilding the shared native worker. The final transport's independent compile/execute and lifecycle checks pass **three Android tests**. The scalar MCP cycle is repeated on the final implementation under `data/test-work/quest-mcp-final/`, preserving its own implementation fingerprint. Qualification receipts remain bound to the implementation that produced them.

The subsequent graphics qualification passed all **21 offscreen raster scenarios** on the same Quest: pixel, vertex, geometry, hull, domain, textures, indexed drawing, MRT, blending, color masks, depth/stencil and MSAA/alpha coverage. It retained original CPU-oracle outputs, correct proposals, deliberate rejection controls where supplied, timestamps and exports. The six-case RayQuery demonstration also accepted the correct variant and rejected the wrong one. Evidence is under `data/test-work/quest-graphics-first/` and `data/reports/quest-ray-query-first/`. Mesh/amplification and dedicated ray pipelines are not exposed by this Quest driver; they are reported unsupported, with no emulation.

To reproduce raster qualification:

```powershell
$env:CYSF_GPU_TEST = '1'
$env:CYSF_TEST_BACKEND = 'vulkan'
$env:CYSF_EXECUTION_TARGET = 'android'
& $py -m pytest app/tests/test_graphics.py -k real_offscreen -q
```

The [Unreal Android/XR workflow](UNREAL_ANDROID.md) now has separate real-device evidence: cooked Global Shader original/correct/wrong APKs, repeated scene readbacks in OpenXR, GPU capture/frame timing and MCP export/cleanup/reopen. Those proofs are explicitly scoped to the controlled host. General mobile Material contribution and whole-game performance still require representative validation.

## Requested performance levels

`benchmark.device_performance_levels` (`{"cpu": 0-5, "gpu": 0-5}`) requests `debug.oculus.cpuLevel` / `debug.oculus.gpuLevel` for timed runs only. The previous values are read first, the requested values are verified after `setprop`, and the originals are restored after each run, including on error or cancellation. Each `measurement.json` records `execution_conditions.performance_levels` (requested and restored values). Effective clocks are not read back.

Trial on Quest 3 / Adreno 740 (scalar demo, 4 rounds × 2 sizes, unrolled candidate): the levels were applied and restored on all 16 timed runs, and the device returned to its original (empty) values. Dispersion was already very low without levels (CV ≈ 0.2 %). With 4/4 the paired-ratio CV went from 0.11 % to 0.09 % (medium) and from 0.065 % to 0.046 % (large), with the same speedups (×1.047 / ×1.043). This is not conclusive on its own. The option matters most for workloads with higher dispersion.
