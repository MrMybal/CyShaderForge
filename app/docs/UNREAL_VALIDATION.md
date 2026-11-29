# Unreal Engine qualification — 0.19.0


[Current user manual · English](../../Documentation/Documentation.html#/en/results/scope) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/results/scope)

This document describes the observed scope of the 0.19 qualification. It reports correctness and durable shader application, with **no Unreal performance claim**. Generated experiments and raw runtime artifacts remain local; the source repository includes the scripts needed to reproduce them.

## Engines and devices

| Configuration | Observed identity |
| --- | --- |
| NVIDIA | GeForce RTX 3090; vendor 4318, device 8708; driver 32.0.16.1047 / 610.47 |
| AMD integrated | Radeon(TM) Graphics; vendor 4098, device 5710; driver 32.0.21030.2001 / 25.10.30.02 |
| Installed engines | UE 5.5.4-40574608, 5.6.1-44394996, 5.7.4-51494982, 5.8.3-58210709 |
| Private source engine | Epic 5.5.4-release, commit `f05afee3d173d875e6c92ca5999efd9f6eb254e4`; source changelist 0 preserved |

GPU clocks, power, temperature, and competing workloads were not controlled. The Unreal qualification performed no GPU timing experiment. Its receipts identify the backend, engine, modules, compiler, GPU, driver, cases, and retained evidence.

## Renderer validation

Six D3D12 paths passed on each of the two devices:

- Mesh pixel: `TBasePassPSFNoLightMapPolicy` with `FLocalVertexFactory`, standard unlit textured material.
- Mesh vertex: `TBasePassVSFNoLightMapPolicy` with `FLocalVertexFactory`, Static Mesh geometry.
- Global pixel: `FSceneCapturePS`, permutation 0.
- Global vertex: `FScreenVS`, permutation 0, in the executed copy pass.
- Lit material: BasePass pixel, Default Lit surface and directional lighting.
- Post-processing: `FPostProcessMaterialPS`, permutation 0, with an actual blendable and `PostProcessInput0`.

Each path used three views at 64×96, 96×96, and 96×64, two warmup frames, and five phases: original, repeated original, candidate, deliberately different coverage probe, and restored original. A correct candidate passed and a separate incorrect candidate was rejected. The probe had to affect every view, and the expected RHI shader had to be created. Additional off-object views were correctly inconclusive.

The matrix retained 390 RGBA32F image readbacks, excluding export duplicates. Numerical comparisons used absolute/relative tolerances of 0.0001 and rejected non-finite values. Simulation was frozen; TAA, motion blur, and auto exposure were disabled. These checks concern declared output images, not every internal buffer or every game scene.

## Existing-project Slate UI extension

The subsequent UIMaterialLab trial exercises its saved linear-gradient UI Material through
`TSlateMaterialShaderPSDefault` and non-instanced `TSlateMaterialShaderVSfalse`, permutation
0, under the installed UE 5.5.4 build. D3D12 and Vulkan SM5/SM6 pass correct/wrong/probe
controls on the RTX 3090 and AMD integrated GPU. Three cases declare 64×64, 127×37 and
31×93 targets, RGBA tints and game times 0, 3 and 7 seconds. Each row retains five phases,
and original images agree across independent workers on each GPU/backend configuration.

The mixed Vulkan sequences retain 60 readbacks per GPU per level (240 across SM5/SM6) and pass actual CyToolsCore
MCP partial export, session cleanup, resume and independent export verification. Their
explicit Material-only mode snapshots five dependency files without loading the target
map. A separate D3D12 pixel SDK trial qualifies that mode on RTX 3090. The full-map D3D12
pixel/vertex proofs remain valid for their recorded module identities and scene bundles.
Original project inputs remain unchanged. See [the UI workflow](UNREAL_UI_MATERIALS.md)
for public preparation/qualification scripts and scope. Full widget behavior, additional
Slate shaders and mobile UI remain separate qualifications. No timing or
production cook authorization follows from these editor trials.

## Native cook and packaged Global Shader

The Editor, Game, ShaderCompileWorker, and AutomationTool were built from the same private UE 5.5 source checkout, with the supplied RenderCore extension. The extension uses thread-safe callbacks, shader-map key contributions, exact build identities, and native captured-job finalization.

`qualify_unreal_cook.py` captured the actual `FCysfRuntimeProbeCS` cook job. A groupshared transformation produced a distinct shader binary. The original and transformed shader passed seven independent integer-oracle cases, with counts 0, 1, 63, 64, 65, 257, and 4097 plus 64 guard elements per buffer. A deliberately incorrect formula was rejected.

The validated source package was installed into the test project's configuration and observed in the recook audit. `qualify_packaged.ps1` staged those exact cooked outputs with the Game from the same engine build. The packaged game passed on NVIDIA and AMD integrated graphics, reporting cooked data and the exact selected shader hash `59B11FB2DF8650BE5D72A78C1FC54AE721AA348E`. Python independently recomputed the verdicts from the binary readbacks. The game used no Editor plugin, CyUI, CyToolsCore, or LLM at runtime.

An earlier exact-hash mismatch exposed missing native stripping/root metadata in isolated compilation. The corrected finalization now matches the cook's canonical shader identity. The mismatch was not accepted by weakening the identity check. Failed attempts and rollback transactions were retained in their histories.

## Material cook path

`qualify_unreal_material_cook.py` captured a real `TBasePassPSFNoLightMapPolicy / FLocalVertexFactory / permutation 0` cook job for the standard surface fixture. Native compilation reproduced the resident shader identity. The equivalent candidate passed the three-view renderer validation; a different probe affected all views, and a separate wrong candidate was rejected.

The package was installed and exercised during a real recook, together with the existing Global override. Thirty additional RGBA32F readbacks were retained. This candidate demonstrates equivalence and durable application; it does not claim a different binary or a speedup. Packaged Material scene rendering and other passes/permutations require separate scenarios.

## Versions, MCP, UI, and automated checks

- All four installed UE versions built/loaded the plugin and captured/compiled a controlled Global Shader. Foreign RenderCore fingerprints were rejected before opaque job deserialization. UE 5.8's 16-character shader hash is handled separately from earlier 40-character hashes and file SHA256 checksums.
- Engine-extension patches passed `git apply --check` on the four versions. The source-engine cook/runtime proof applies to UE 5.5 only.
- Three real CyToolsCore MCP runs exercised scene export, compilation, validation, task cleanup, resumed exports, wrong-candidate rejection, and dataset export on AMD integrated graphics. They retained 90 additional image readbacks.
- CyUI was launched with correct/rejected scene and source-Material experiments. The Editor Tools menu compiled; human menu interaction was not qualified by those UI captures.
- The delivery recorded 345 passing CPU tests and 87 subsequent targeted contract checks. These synthetic tests cover schemas, readback tampering, identity, coverage, history, installation/rollback, cook routing, and runtime oracles; they are not GPU measurements.
- The offline delivery audit rechecked 15 experiments, 420 matrix/Material readbacks, 375 native-archive files, and 1,871 packaged files. `audit_unreal019.py` can repeat verification when the corresponding locally retained evidence is available.

## Reproduce and interpret

Start with [UNREAL_SOURCE_BUILD.md](UNREAL_SOURCE_BUILD.md). The [scene contract](UNREAL_SCENES.md) and [cook/runtime workflow](UNREAL_COOK.md) describe the commands, required inputs, installation transactions, and result states. Use explicit engine/host paths and adapter indices for your own machine. Cook completion, observed substitution, runtime correctness, and whole-game performance remain separate claims.

The compiler hook is shared across shader families. Representative replay remains unqualified for Niagara, OCIO, Compute Framework, additional vertex factories, specialized shader maps, ray tracing, mesh/work graphs, and additional permutations until their real scenarios are exercised. Unreal Vulkan startup previously timed out during initial global-cache compilation, without a completed readback. Intel, Android/Quest hardware, and Unreal Vulkan RHI execution are not certified by the results above.
