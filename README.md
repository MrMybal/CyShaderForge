# CyShaderForge

**AI-assisted HLSL shader experiments with real GPU validation, reproducible measurements, and Unreal Engine integration.**

CyShaderForge starts with an existing shader, gives an AI agent its source and constraints, compiles proposed transformations, checks their outputs, and measures eligible variants on the GPU. Every attempt remains in a resumable experiment, including rejected candidates and useful intermediate steps. Exported shaders run without an AI model.

The current version is **0.19.0**. The standalone application targets **Windows x64**, **DirectX 12**, **Vulkan**, and **DXC**. Its core is available through a CLI and **CyMCPSDK**; the desktop interface uses **CyUI**.

An **Android ARM64 Vulkan runner** executes compute, offscreen raster and supported inline RayQuery workloads on an authorized Meta Quest over ADB. A separate **Unreal Android/OpenXR harness** builds cooked qualification APKs and verifies their readbacks on the headset. See [Quest setup and qualification](app/docs/QUEST.md) and [Unreal Android/XR](app/docs/UNREAL_ANDROID.md).

## What it does

- Compile and execute HLSL compute shaders and supported graphics/ray-tracing pipelines on actual hardware.
- Describe buffers, textures, samplers, constants, dispatches, draws, fixtures, tolerances, and transformation constraints in a versioned project format.
- Reject incorrect outputs before considering a variant for performance comparisons.
- Record GPU/driver/compiler identities, execution conditions, raw samples, numerical differences, and reasons for acceptance or rejection.
- Preserve a branchable transformation history, resume experiments, compare sources, and export selected variants with their reports.
- Retain structured transformation recipes, evidence, and scores per hardware configuration; export datasets for future training. No trained model is bundled.
- Detect repeated, renamed and similar HLSL functions, their callers and dependency contexts through an incremental local index, CyUI and CyMCPSDK. See [function discovery](app/docs/HLSL_FUNCTION_INDEX.md).
- Capture Unreal compiler jobs, validate supported shaders in the Unreal renderer, and apply validated source overrides during an audited cook.

Compilation support, GPU execution, correctness validation, and a measured improvement are separate results. See the [support matrix](app/docs/SUPPORT_MATRIX.md) for stage and resource limitations.

## Unreal Engine

The optional Unreal integration keeps engine types outside the standalone core. It includes an Editor plugin, a compiler bridge, a source-engine extension, scene-based validation, persistent project overrides with rollback, and an optional runtime qualification harness.

The 0.19 qualification covers:

| Path | Verified scope |
| --- | --- |
| UE 5.5, 5.6, 5.7, 5.8 | Plugin build/load, native Global Shader capture and compilation, exact compiler-build identity checks |
| UE 5.5 / D3D12 | Six renderer paths on RTX 3090 and AMD integrated graphics: Global vertex/pixel, Mesh Material vertex/pixel, lit material, and post-processing |
| UE 5.5.4 / existing-project UI Material / D3D12 | UIMaterialLab gradient, Slate pixel and non-instanced vertex shaders, declared dimensions/tints/game times; distinct correct/wrong/probe controls on RTX 3090 and AMD integrated graphics, export/resume and actual MCP session cleanup |
| UE 5.5.4 / isolated UI Material / Vulkan SM5 and SM6 | The same Slate pixel/vertex controls on RTX 3090 and AMD integrated graphics through actual MCP, mixed shader sequences, partial export/cleanup/resume; Material-only dependencies without loading the target map |
| UE 5.5 source / Global compute | Actual cook capture, a distinct groupshared variant, correct/wrong GPU cases, persistent installation, audited recook, and the exact selected shader in a packaged game on both GPUs |
| UE 5.5 source / Mesh Material | Actual BasePass pixel cook job, three-view renderer validation, wrong-candidate rejection, persistent installation, and audited recook |
| UE 5.5.4 / Android Vulkan | Exact mobile cook/compile hashes, original/correct/incorrect Global Shader APKs on Quest 3, CPU oracle and guards, persistent history and export |
| UE 5.5.4 / declared compute buffers | One APK, explicit uint32 input/scalar cases, original/candidate/restored trials; correct groupshared control accepted and output/guard errors rejected on Quest 3 |
| UE 5.5.4 / declared compute textures | One APK, R32_UINT Texture2D mip chains, exact selected-mip outputs; correct groupshared control accepted, wrong outputs/mips and guard corruption rejected on Quest 3 |
| UE 5.5.4 / cooked mobile Material | Selected BasePass pixel and vertex on Quest 3: one APK, exact native shader substitution, visible probes, distinct correct/wrong controls, restored originals and MCP export/reopen |
| UE 5.5.4 / mobile scene plans | Named camera plans and portrait/landscape extents; `M_Lit` BasePass pixel/vertex correct/wrong/probe checks in four views, prepare/resume with retained attempts |
| UE 5.5.4 / mobile HDR post-processing | `FPostProcessMaterialPS` and UV-consuming `FPostProcessMaterialVS` on Quest 3: four-view correct/wrong/probe checks and restored originals; separate profiles with filmic tonemapper off, or on with an explicit quantization-dither amplitude |
| UE 5.5.4 / declared temporal inputs | Automatic-dither post-process pixel/vertex checks at indices 0 and 3 across four cameras (eight cases), with an untimed full-plan warmup and native sequence acknowledgements |
| UE 5.5.4 / OpenXR on Quest 3 | Three repeated cooked scene views, real stereo/VR focus, 42 positive capture GPU intervals and 60 GPU frame samples; unstable series identified |

The cook substitution requires the supplied **RenderCore extension in a source engine build**. An Installed Build can capture/compile supported jobs and run the documented validation paths; it cannot activate hooks that were never compiled into its engine. Installed engines are not patched automatically.

The shared compiler hook preserves shader family, frequency, permutation, vertex factory, pipeline, and compilation context. Representative execution still needs the real resources and passes that use the shader. Niagara, OCIO, Compute Framework, specialized shader maps, additional vertex factories, and ray/mesh/work-graph scene scenarios need their own replay providers and qualification. Android/XR has its own scoped real-device proofs; the D3D12 results do not qualify additional mobile paths. The optional cooked-library runtime hook validates selected mobile Material contributions in a development harness; it supplies no production cook authorization.

- [Unreal workflow and plugin](app/docs/UNREAL.md)
- [Scene validation and provider interface](app/docs/UNREAL_SCENES.md)
- [Existing-project trials and Slate UI materials](app/docs/UNREAL_UI_MATERIALS.md)
- [Resumable scene validation suites](app/docs/UNREAL_SCENE_SUITES.md)
- [Persistent overrides, cook audit, and packaged runtime](app/docs/UNREAL_COOK.md)
- [Map/mesh material inspection and target-platform Material capture](app/docs/UNREAL_ASSET_AUDIT.md)
- [Identical-input tests of generated Unreal Material evaluation](app/docs/UNREAL_MATERIAL_DIFFERENTIAL.md)
- [Source-engine build and end-to-end reproduction](app/docs/UNREAL_SOURCE_BUILD.md)
- [English qualification summary](app/docs/UNREAL_VALIDATION.md)
- [Cooked Android and OpenXR qualification](app/docs/UNREAL_ANDROID.md)
- [Cooked mobile Material pixel/vertex validation](app/docs/UNREAL_ANDROID_MATERIAL.md)
- [Android camera plans and resumable qualification](app/docs/UNREAL_ANDROID_SCENARIOS.md)
- [Mobile HDR and post-process workflow](app/docs/UNREAL_ANDROID_POST_PROCESS.md)

Several detailed engineering documents are currently in French; commands, schemas, and APIs are included in the repository.

## Build on Windows

Prerequisites:

- Windows x64 and Python 3.11 or later.
- Visual Studio 2022 with Desktop development with C++, CMake, and a Windows SDK providing DXC.
- A GPU driver supporting the backend and features you intend to test.
- A local CyMCPSDK checkout or access to the pinned upstream revision, plus CyUI. Unreal integration additionally requires your own licensed Unreal installation/source access.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File .\app\scripts\setup.ps1
```

Setup creates `runtime/python`, checks out pinned dependencies, downloads the official SPIR-V-capable DXC archive with a checksum check, builds CyMCPSDK, the native workers and the desktop launcher, generates deterministic demonstrations, and runs the tests that do not require a GPU or Unreal. Dependency revisions and Python versions are recorded in [dependencies.lock.json](app/dependencies.lock.json) and [requirements.lock.txt](app/requirements.lock.txt).

Launch the UI with `CyShaderForge.exe`, or use the CLI below. The virtual environment is local to your checkout; run setup on each machine.

To rebuild the native launcher, GPU workers and CyMCPSDK bridge:

```powershell
powershell -ExecutionPolicy Bypass -File .\app\scripts\build.ps1
```

The build uses a sibling `CyMCPSDK` source checkout when present. Pass `-CyMCPSDKRoot` to select a different checkout. The fallback revision is **CyMCPSDK 0.7.1** (`34d4bca`), recorded in [dependencies.lock.json](app/dependencies.lock.json). The launcher is copied to the repository root. The Release workers and `cysf-cymcp.dll` are built under `runtime/build/Release/`. Run `runtime/python/Scripts/python.exe app/tool.py sdk-version` to check the SDK revision loaded by the application.

D3D12 compilation uses DXC from PATH or the Windows SDK. `CYSF_DXC` and `CYSF_WORKER` can select explicit executables. Vulkan uses the system Vulkan loader and the separate SPIR-V compiler; `CYSF_DXC_SPIRV` and `CYSF_VULKAN_WORKER` override those paths. Setup does not install a GPU driver or a full Vulkan SDK.

## Run a complete demonstration

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
& $py app/cysf.py devices --backend vulkan

powershell -ExecutionPolicy Bypass -File .\app\scripts\demo.ps1 -Backend d3d12 -Adapter 0
powershell -ExecutionPolicy Bypass -File .\app\scripts\demo.ps1 -Backend vulkan -Adapter 0
```

Use an adapter index returned by that backend's `devices` command. The demonstration checks the original against an independent CPU oracle, evaluates a correct loop-unrolled candidate, rejects an intentionally incorrect candidate, and exports the correct one with its report. A correct variant is retained even when it has no measured speedup. Each run uses a new output directory.

For a connected Quest with developer mode/USB debugging enabled:

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

The standalone Quest path records Android/SoC/firmware/driver identity, GPU timestamp samples, separate ADB transfer times and available thermal/battery conditions. The [separate Unreal workflow](app/docs/UNREAL_ANDROID.md) provides APK build/run/validation commands and the CyUI **Quest / XR** tab. No packaged Material or whole-game speedup is claimed.

The same workflow is available as individual commands:

```powershell
& $py app/cysf.py run app/demo/project.cysf.json --adapter 0 --conditions 'Idle machine; clocks and power not locked'
# Use the experiment path returned by run:
& $py app/cysf.py prepare EXPERIMENT --strategy loop_unroll
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/unrolled.hlsl --adapter 0
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/incorrect.hlsl --adapter 0
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

`candidate --parent VARIANT_ID` explores from a selected intermediate. Ctrl+C requests cancellation and waits for the isolated worker to stop. CLI stdout contains JSON; a rejected candidate has an explicit result state.

## Integrated assistant and MCP

The **Assistant** tab, CLI and external MCP clients share a catalogue of **79 operations**, including **16 controls for the open desktop**. The assistant can switch tabs, open projects and experiments, edit HLSL and test drafts, save a reviewed revision, and start, display or cancel jobs in the window. In the integrated chat, enable changes for the message when you want it to write.

Choose a tool-capable API or Ollama in the Assistant tab. To operate a running Unreal editor, supply the configuration exported by CyUEMCPSDK in the **Configuration MCP Unreal** field or through `--unreal-mcp-config`. The assistant discovers the selected editor's tools under `editor_`.

Discover or invoke operations from the terminal.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation desktop_run
& $py app/cysf.py invoke unreal_workloads
```

To enable MCP for the open window, launch `CyShaderForge.exe --mcp-port 8766`. With the default **Free** profile, connect an MCP client to `http://127.0.0.1:8766/mcp` using the address alone. Every registered operation is available without a token or an extra confirmation. The listener binds to loopback and validates arguments in every profile.

From another terminal, read the open workspace with the connected CLI.

```powershell
& .\runtime\python\Scripts\python.exe app/cysf.py --connect http://127.0.0.1:8766/v1 invoke workspace_context
```

To require a token and enforce the selected identity's permissions, set `CYSF_MCP_TOKEN` and launch with `--mcp-profile protected_access`. Explicit profile choices are saved per data directory. See the [CyMCPSDK integration guide](app/docs/CYMCP.md) for all four profiles, provider settings and the desktop and Unreal workflows.

The standalone stdio server can also be started directly.

```powershell
& $py app/tool.py --data-dir data/mcp mcp
```

Adapt the absolute paths in [mcp.example.json](app/mcp.example.json) to your checkout. CyMCPSDK provides the MCP transports and the assistant. CyShaderForge persists jobs, applies application permissions and owns its worker processes.

A typical MCP session:

1. Call `op_run` with the project and adapter inside `parameters`, then wait for the job with `cy_get_job`.
2. Call `op_prepare` to obtain source, includes, constraints, hardware context, memory recipes, and prior feedback.
3. Have your agent generate a transformation and submit complete HLSL through `op_propose`, with its parent and change metadata.
4. Inspect validation and measurements, then continue from a chosen node.
5. Call `op_export` to a persistent directory **before** `cy_finish_task`; temporary MCP task workspaces are cleaned up by design.

The `op_*` calls start asynchronous jobs. Completion of the transport call is not completion of the GPU experiment. Exported experiments can be resumed after task cleanup. See the [SDK example](app/scripts/sdk_example.py) and [transformation memory documentation](app/docs/TRANSFORMATION_MEMORY.md).

An optional HTTP model connector also exists for `cysf optimize`, configured through `CYSF_LLM_URL`, `CYSF_LLM_MODEL`, and optionally `CYSF_LLM_API_KEY`. Its transport has deterministic local-server tests; no real model inference is claimed by the current qualification. MCP/SDK does not require this connector.

## Correctness and measurement

Projects declare multiple input sizes, boundary cases, reference outputs, numerical tolerances, and allowed precision changes. Integer comparisons are exact. Floating-point comparisons use:

```text
abs(actual - reference) <= absolute_tolerance + relative_tolerance * abs(reference)
```

Standalone benchmarks use GPU timestamp queries, warmups, repetitions, raw samples, medians, dispersion, and paired original/candidate runs. Compilation, initialization, transfers, and GPU execution are recorded separately; transfer durations are host wall times. GPU outputs are reset between dispatches. Results are keyed by the actual hardware, driver, backend, compiler, and experiment conditions.

The default stencil demonstration uses nine correctness inputs, with partial thread groups, integer overflow, zero inputs, and fixed pseudo-random data. Its performance policy alternates original/candidate order across four pairs and two sizes, with 10 warmups and 31 samples per pass. An improvement must clear the configured speedup and stability thresholds. These are demonstration settings, not universal performance claims.

Unreal 0.19 work focuses on correctness, execution coverage, and durable application. Scene validation requires a deliberately different probe visible in every declared view, stable repeated/restored originals, and matching RHI shader identities. No Unreal performance improvement is claimed. A shader-level win would still require representative whole-game measurements.

## Tests and qualification

```powershell
& $py -m pytest -q -m 'not gpu and not unreal'

# Real hardware tests, with the selected backend/adapter:
$env:CYSF_GPU_TEST = '1'
$env:CYSF_TEST_ADAPTER = '0'
$env:CYSF_TEST_BACKEND = 'vulkan' # or d3d12
& $py -m pytest -q -m 'gpu and not unreal'
```

Python sources are formatted with ruff (`pip install -r app/requirements-dev.txt`, then `ruff format` at the repository root; settings are in `pyproject.toml`).

Real Unreal tests are explicitly gated and require a built host. See the Unreal documents for their environment settings and scripts. The 0.19 qualification recorded **345 passing CPU tests**, **87 subsequent targeted contract checks**, and **three real MCP scene runs**. GPU proofs cover the named scenes and devices only; these test counts do not certify arbitrary projects.

The subsequent [scene-suite development qualification](app/docs/UNREAL_SCENE_SUITES.md#executed-qualification) passes **361 CPU/transport tests** and a real AMD MCP cycle with partial export, session cleanup, resumed execution, and correct/rejected/inconclusive rows. Its 35 new image readbacks verify the suite workflow; they make no additional shader-family or performance claim.

The [Android runner qualification](app/docs/QUEST.md#reproduce-the-qualification) passes **375 CPU/transport tests**, two Windows Vulkan regression cases and actual Quest 3 compute/MCP cycles for scalar buffers, three-pass buffer/texture sequences and texture descriptor arrays. Remote deadlines, cancellation, export and resume are checked separately. These results do not qualify Unreal Android/XR scenes.

The preceding Quest graphics and Unreal milestone added **21 actual raster scenarios**, a six-case inline RayQuery cycle, and cooked Android Global Shader original/correct/wrong APKs. The OpenXR scene check retains repeated images and GPU capture/frame samples. That regression passed **387 CPU tests**, **82 final targeted checks**, and a **real Unreal Android MCP cycle** with compilation, validation, memory, export, session cleanup and reopen. See [UNREAL_ANDROID.md](app/docs/UNREAL_ANDROID.md) for commands, hashes, instability and remaining coverage limits.

The subsequent [mobile Material milestone](app/docs/UNREAL_ANDROID_MATERIAL.md) passes **400 CPU tests**, **68 final targeted checks**, real cooked BasePass **pixel and vertex** correct/wrong/probe cycles on Quest 3, and a real **Material MCP cycle** through export, cleanup and reopen. The CyUI acceptance/rejection panels also pass native smoke checks. Evidence is scoped to the declared three-camera surface fixture; no Material or whole-game performance gain is claimed.

The [camera-plan and lit Material extension](app/docs/UNREAL_ANDROID_SCENARIOS.md) passes **415 CPU/transport tests**, real `M_Lit` BasePass pixel/vertex correct/wrong cycles in four declared views, and a **real MCP plan/Material export-cleanup-reopen cycle**. Earlier three-view exports remain verifiable. Mesh-component and post-process-volume residency discovery is implemented; each additional shader path still requires a visible probe. No performance gain is claimed.

The [mobile HDR post-process milestone](app/docs/UNREAL_ANDROID_POST_PROCESS.md) passes **426 CPU/transport tests**, **38 final contract checks**, and a **real post-process MCP cycle** through validation, memory, export, cleanup and reopen. Real Quest 3 pixel and vertex trials accept distinct correct binaries with zero BGRA8 channel error and reject incorrect controls in four views. Persistent view state, effective capture flags, the declared no-filmic-tonemapper profile and visible probes prevent shader residency from being mistaken for execution. CyUI acceptance/rejection panels are verified. These results cover the named fixtures and final BGRA8 outputs; additional post-process inputs, blendable locations, stereo profiles and whole-game gains require separate qualification.

The subsequent **filmic tonemapper profile** also passes real Quest 3 pixel/vertex correct, wrong and visible-probe checks in four views, plus a **real MCP validation-memory-export-cleanup-reopen cycle**. Its explicit `backbuffer_dither_bits: 32` controls only temporal quantization-dither amplitude; outputs remain BGRA8 and numerical tolerances are unchanged. The regression passes **440 software tests**. The rendering setting is verified in native receipts and retained per experiment/memory configuration; a fresh process returns to the default. This result does not qualify Unreal's automatic dither profile or claim a performance gain. See the [tonemapper plan](examples/unreal/android-post-process-tonemapper-plan.v1.json) and [workflow](app/docs/UNREAL_ANDROID_POST_PROCESS.md).

The [declared temporal-input extension](app/docs/UNREAL_ANDROID_TEMPORAL.md) passes **462 software tests**, real Quest 3 post-process pixel/vertex correct/wrong/probe checks in **eight cases**, and a **real MCP memory-export-cleanup-reopen cycle**, retaining Unreal's automatic dither amplitude and unchanged BGRA8 tolerances. A full untimed plan pass settles capture allocations/caches before references; per-case frame/output indices 0 and 3 make the declared sequence inputs reproducible. Both correct controls have zero channel error. CyUI shows the indices and warmup policy; earlier exports remain verifiable. This qualifies the listed temporal inputs, not arbitrary animation, all game frames or whole-game performance.

The [prepared Quest campaign manager](app/docs/UNREAL_ANDROID_CAMPAIGNS.md) groups up to sixteen explicitly compiled mobile Material vertex/pixel and controlled Global compute candidates with their required APKs, probes or camera plans. Mixed rows share the same persistent ledger; each adapter preserves its own oracle and evidence contract. CLI, CyMCPSDK and the CyUI **Campagnes Quest** tab prepare portable snapshots, run rows sequentially without compilation, retain failures and resume pending work. Explicitly imported prior results are labelled `retained`; they are never presented as fresh headset trials. This orchestration extension does not establish additional shader coverage or performance gains. An optional verified next-run preview lists queued rows, application launches, raw readbacks and required APKs without connecting to the headset or crediting a new result. A fresh non-XR Quest 3 / UE 5.5.4 qualification now runs six controlled compute/pixel/vertex rows through twenty application processes: three correct candidates accepted, three incorrect candidates rejected, partial export/resume and final independent reopen verified. This adds controlled campaign-execution evidence, with no performance gain claim.

The [declared Unreal compute-buffer extension](app/docs/UNREAL_ANDROID_BUFFERS.md) adds explicit uint32 input arrays and scalar cases to the one-APK runtime path. Its nine-case Quest 3 qualification retains 81 buffers across original/candidate/restored trials for three distinct controls: one correct candidate passes, one output error and one guard-writing error are rejected. A separate real MCP cycle adds 27 buffers and verifies memory, export, cleanup and reopen. The `buffer_compute` campaign adapter, CLI and CyUI use the same input-plan contract. This fixed ABI does not qualify arbitrary Global resources or performance gains.

The [compute-texture extension](app/docs/UNREAL_ANDROID_TEXTURES.md) adds complete literal R32_UINT mip chains, explicit mip selection and two-dimensional dispatch. Twelve Quest 3 cases exercise odd extents, partial workgroups, intermediate/terminal mips and integer overflow. Four distinct controls produce 144 raw buffers: one accepted candidate and three rejected candidates for wrong outputs, wrong mip and guard corruption. A separate actual MCP cycle adds 36 buffers and verifies memory/export/cleanup/reopen. Buffer and texture validations share their evidence lifecycle while preserving distinct oracles, configuration IDs and backward-compatible records. The fixed texture ABI does not qualify filtering, floating point or arbitrary Unreal resources; no gain is claimed.

Qualification scripts generate local evidence under `data/`: sources, captures, raw readbacks, histories, receipts, and exports. Unreal fixture commands generate their test materials, textures, and maps in the host project. These generated assets and experiments, native archives, downloaded engines, and runtime binaries are not distributed in this source repository. The [qualification summary](app/docs/UNREAL_VALIDATION.md) states the observed scope; use the supplied scripts to generate evidence on your own configuration.

## Project structure and documentation

| Path | Purpose |
| --- | --- |
| `app/cyshaderforge/` | Independent orchestration core, schemas, validation, history, memory, and integration contracts |
| `app/native/` | Isolated D3D12/Vulkan GPU workers and desktop launcher |
| `app/desktop.py` | CyUI desktop application |
| `app/demo/`, `examples/` | Deterministic shaders, fixtures, and integration examples |
| `integrations/unreal/` | Unreal plugins, engine-extension generator, host preparation, and packaging tools |
| `app/scripts/`, `app/tests/` | Build, qualification, export, and regression tools |

- [Architecture and backends](app/docs/ARCHITECTURE.md)
- [Project format v1](app/docs/PROJECT_FORMAT.md) and [v2](app/docs/PROJECT_FORMAT_V2.md)
- [Support matrix](app/docs/SUPPORT_MATRIX.md) and [Vulkan contract](app/docs/VULKAN.md)
- [Android / Meta Quest runner](app/docs/QUEST.md)
- [Integration format](app/docs/INTEGRATION.md)
- [Unreal scenes](app/docs/UNREAL_SCENES.md) and [cook workflow](app/docs/UNREAL_COOK.md)

Standalone D3D12/Vulkan paths have been exercised on NVIDIA and AMD integrated graphics under Windows x64. Compute, raster, inline RayQuery and the named Unreal Android/OpenXR fixtures have run on Quest 3 / Adreno 740. Intel, Linux, Windows ARM64, other Android devices and additional Unreal mobile scenes need separate qualification. Feature-specific limits include dynamic ray-tracing scenes, some MSAA depth/stencil readbacks, mixed compute/raster sequences, and bindless resources; consult the matrix before selecting a workload.

## Dependencies and license

The standalone CyShaderForge application is provided under the [GNU General Public License version 3](LICENSE) (`GPL-3.0-only`), copyright 2026 Cyberalien. Third-party components retain their own licenses; see [LICENCES/SOURCES.md](LICENCES/SOURCES.md).

- [CyMCPSDK](https://github.com/MrMybal/CyMCPSDK): Native operation registry, MCP transports and the Conversation service.
- [CyUI](https://github.com/MrMybal/CyUI): desktop interface.
- [DXC](https://github.com/microsoft/DirectXShaderCompiler), [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers), [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect), and [nlohmann/json](https://github.com/nlohmann/json): compilation, reflection, native API declarations, and JSON support.
- [CyGPUInspector](https://github.com/MrMybal/CyGPUInspector) was evaluated separately; none of its code or binaries are incorporated.

Unreal Engine is supplied separately by the developer under Epic's applicable license. No Unreal Engine source checkout or packaged engine distribution is included here.
