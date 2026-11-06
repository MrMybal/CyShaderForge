# CyShaderForge

**AI-assisted HLSL shader experiments with real GPU validation, reproducible measurements, and Unreal Engine integration.**

CyShaderForge starts with an existing shader, gives an AI agent its source and constraints, compiles proposed transformations, checks their outputs, and measures eligible variants on the GPU. Every attempt remains in a resumable experiment, including rejected candidates and useful intermediate steps. Exported shaders run without an AI model.

The current version is **0.19.0**. The standalone application targets **Windows x64**, **DirectX 12**, **Vulkan**, and **DXC**. Its core is available through a CLI and **CyToolsCore MCP/SDK**; the desktop interface uses **CyUI**.

## What it does

- Compile and execute HLSL compute shaders and supported graphics/ray-tracing pipelines on actual hardware.
- Describe buffers, textures, samplers, constants, dispatches, draws, fixtures, tolerances, and transformation constraints in a versioned project format.
- Reject incorrect outputs before considering a variant for performance comparisons.
- Record GPU/driver/compiler identities, execution conditions, raw samples, numerical differences, and reasons for acceptance or rejection.
- Preserve a branchable transformation history, resume experiments, compare sources, and export selected variants with their reports.
- Retain structured transformation recipes, evidence, and scores per hardware configuration; export datasets for future training. No trained model is bundled.
- Capture Unreal compiler jobs, validate supported shaders in the Unreal renderer, and apply validated source overrides during an audited cook.

Compilation support, GPU execution, correctness validation, and a measured improvement are separate results. See the [support matrix](app/docs/SUPPORT_MATRIX.md) for stage and resource limitations.

## Unreal Engine

The optional Unreal integration keeps engine types outside the standalone core. It includes an Editor plugin, a compiler bridge, a source-engine extension, scene-based validation, persistent project overrides with rollback, and an optional runtime qualification harness.

The 0.19 qualification covers:

| Path | Verified scope |
| --- | --- |
| UE 5.5, 5.6, 5.7, 5.8 | Plugin build/load, native Global Shader capture and compilation, exact compiler-build identity checks |
| UE 5.5 / D3D12 | Six renderer paths on RTX 3090 and AMD integrated graphics: Global vertex/pixel, Mesh Material vertex/pixel, lit material, and post-processing |
| UE 5.5 source / Global compute | Actual cook capture, a distinct groupshared variant, correct/wrong GPU cases, persistent installation, audited recook, and the exact selected shader in a packaged game on both GPUs |
| UE 5.5 source / Mesh Material | Actual BasePass pixel cook job, three-view renderer validation, wrong-candidate rejection, persistent installation, and audited recook |

The cook substitution requires the supplied **RenderCore extension in a source engine build**. An Installed Build can capture/compile supported jobs and run the documented validation paths; it cannot activate hooks that were never compiled into its engine. Installed engines are not patched automatically.

The shared compiler hook preserves shader family, frequency, permutation, vertex factory, pipeline, and compilation context. Representative execution still needs the real resources and passes that use the shader. Niagara, OCIO, Compute Framework, specialized shader maps, additional vertex factories, and ray/mesh/work-graph scene scenarios need their own replay providers and qualification. Unreal Vulkan RHI execution and Quest/Android hardware execution are not qualified by these D3D12 results. Packaged Material scene images remain separate from the packaged Global compute proof.

- [Unreal workflow and plugin](app/docs/UNREAL.md)
- [Scene validation and provider interface](app/docs/UNREAL_SCENES.md)
- [Persistent overrides, cook audit, and packaged runtime](app/docs/UNREAL_COOK.md)
- [Source-engine build and end-to-end reproduction](app/docs/UNREAL_SOURCE_BUILD.md)
- [English qualification summary](app/docs/UNREAL_VALIDATION.md)

Several detailed engineering documents are currently in French; commands, schemas, and APIs are included in the repository.

## Build on Windows

Prerequisites:

- Windows x64 and Python 3.11 or later.
- Visual Studio 2022 with Desktop development with C++, CMake, and a Windows SDK providing DXC.
- A GPU driver supporting the backend and features you intend to test.
- Access to the upstream CyToolsCore and CyUI repositories. Unreal integration additionally requires your own licensed Unreal installation/source access.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File .\app\scripts\setup.ps1
```

Setup creates `runtime/python`, checks out pinned dependencies, downloads the official SPIR-V-capable DXC archive with a checksum check, builds the native workers and desktop launcher, generates deterministic demonstrations, and runs the tests that do not require a GPU or Unreal. Dependency revisions and Python versions are recorded in [dependencies.lock.json](app/dependencies.lock.json) and [requirements.lock.txt](app/requirements.lock.txt).

Launch the UI with `CyShaderForge.exe`, or use the CLI below. The virtual environment is local to your checkout; run setup on each machine.

To rebuild only the native workers and launcher:

```powershell
powershell -ExecutionPolicy Bypass -File .\app\scripts\build.ps1
```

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

## AI agents through CyToolsCore

MCP/SDK is the primary AI workflow. An agent uses its own model and submits transformations through the same operations as the CLI. The core has no dependency on CyUI, and the exported shader has no dependency on a model.

```powershell
& $py app/tool.py --data-dir data/mcp mcp
```

Adapt the absolute paths in [mcp.example.json](app/mcp.example.json) to your checkout. CyToolsCore provides jobs, sessions, access controls, progress, cancellation, JSONL, HTTP, and MCP transports.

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

Real Unreal tests are explicitly gated and require a built host. See the Unreal documents for their environment settings and scripts. The 0.19 qualification recorded **345 passing CPU tests**, **87 subsequent targeted contract checks**, and **three real MCP scene runs**. GPU proofs cover the named scenes and devices only; these test counts do not certify arbitrary projects.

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
- [Integration format](app/docs/INTEGRATION.md)
- [Unreal scenes](app/docs/UNREAL_SCENES.md) and [cook workflow](app/docs/UNREAL_COOK.md)

Standalone D3D12/Vulkan paths have been exercised on NVIDIA and AMD integrated graphics under Windows x64. Intel, Linux, Windows ARM64, and Adreno/Snapdragon/Quest require further development or qualification. Feature-specific limits include dynamic ray-tracing scenes, some MSAA depth/stencil readbacks, mixed compute/raster sequences, and bindless resources; consult the matrix before selecting a workload.

## Dependencies and license

CyShaderForge is provided under the [MIT license](LICENSE). Third-party components retain their own licenses; see [LICENCES/SOURCES.md](LICENCES/SOURCES.md).

- [CyToolsCore](https://github.com/MrMybal/CyToolsCore): MCP/SDK, jobs, sessions, and transport.
- [CyUI](https://github.com/MrMybal/CyUI): desktop interface.
- [DXC](https://github.com/microsoft/DirectXShaderCompiler), [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers), [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect), and [nlohmann/json](https://github.com/nlohmann/json): compilation, reflection, native API declarations, and JSON support.
- [CyGPUInspector](https://github.com/MrMybal/CyGPUInspector) was evaluated separately; none of its code or binaries are incorporated.

Unreal Engine is supplied separately by the developer under Epic's applicable license. No Unreal Engine source checkout or packaged engine distribution is included here.
