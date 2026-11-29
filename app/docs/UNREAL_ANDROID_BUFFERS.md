# Declared Unreal compute buffers on Android


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/buffers) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/buffers)

The `FCysfBufferProbeCS` workload adds explicit input data and scalar parameters to the cooked Unreal harness. A single Development APK runs the original, a compiled candidate, and a restored original in separate processes. This is a correctness workload for a fixed resource ABI, qualified on **UE 5.5.4 / Vulkan / Quest 3 / Adreno 740**. It does not establish support for arbitrary Global shaders, textures, floating point resources, Niagara workloads, other engine versions or performance gains.

R32_UINT Texture2D mip inputs now have a [separate declared workload](UNREAL_ANDROID_TEXTURES.md). Its oracle and plan are distinct; existing buffer proofs keep their original scope and remain verifiable through the shared lifecycle.

## Resource and dispatch contract

The harness owns the CPU submission and resources:

| HLSL declaration | Meaning |
|---|---|
| `uint Count` | Number of declared input/output elements |
| `uint Multiplier`, `Addend`, `XorMask` | Per-case uint32 scalar parameters |
| `StructuredBuffer<uint> Input` | Uploaded declared input elements, SRV |
| `RWStructuredBuffer<uint> Output` | Output elements followed by 64 guards, UAV |
| `[numthreads(64,1,1)]` | Fixed workgroup dimensions |

The dispatch is `max(1, ceil(Count / 64))` groups. An empty case still launches one group; the input allocation contains a dummy zero and all 64 output elements are guards. Output and guard elements are cleared to `0xcdcdcdcd` before dispatch. Every valid output must equal `((Input[i] * Multiplier + Addend) modulo 2^32) XOR XorMask`. All guards must retain their sentinel. Comparisons are exact; this contract has no precision or tolerance override.

Candidates preserve entry point, resource bindings, parameter layout and workgroup dimensions. Transformations can change how inputs are read and intermediate values are computed, including shared memory and barriers, provided every case and guard remains correct. A different resource ABI needs its own native workload and oracle.

## Compute plan v1

The [schema](../cyshaderforge/schemas/unreal-buffer-compute-plan-v1.schema.json) describes `CyShaderForge.UnrealBufferComputePlan` v1. For example:

```json
{
  "schemaVersion": 1,
  "kind": "CyShaderForge.UnrealBufferComputePlan",
  "cases": [
    {"id": "empty", "inputs": [], "multiplier": 3, "addend": 7, "xor_mask": 0},
    {"id": "overflow", "inputs": [0, 1, 2147483648, 4294967295], "multiplier": 4294967295, "addend": 5, "xor_mask": 2147483648}
  ]
}
```

Plans contain 1–16 cases with unique case-insensitive ASCII IDs of 1–64 letters, digits, underscores or hyphens. Arrays contain at most 65,536 uint32 elements per case and 262,144 across the plan. Scalars and array values are integers in `[0, 4294967295]`; booleans, float literals and unknown fields are rejected. The input file and its formatted transfer representation must fit within four MiB. Inputs are explicit values, so another machine does not depend on a random generator or a local data file.

The [nine-case example](../../examples/unreal/buffer-compute-plan.v1.json) covers empty input, a single maximum integer, integer boundaries and overflow, a zero multiplier, counts 63/64/65, and seeded literal arrays of 257 and 4097 elements. Reports identify the cases actually executed; passing these fixtures is not proof for all possible inputs.

## Prepare and run

Use the current public harness in a private source-engine host with the optional cooked-library runtime hook compiled for Android. See [Unreal Android setup](UNREAL_ANDROID.md). Build/cook the APK, then capture the exact mobile job. The plugin's editor and Android binaries must both contain the new `FCysfBufferProbeCS` registration.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'D:/UnrealEngine-5.5.4'
$hostProject = 'D:/PrivateHost/ShaderForgeHost.uproject'
# Build both editor and Android harness binaries and package the controlled scene.
powershell -ExecutionPolicy Bypass -File integrations/unreal/build_android.ps1 -Engine $engine -HostProject $hostProject -Destination data/buffer-apk

$env:PYTHONPATH = 'app'
& $py app/scripts/qualify_unreal_android_buffer.py --engine $engine --host-project $hostProject --apk data/buffer-apk/archive/Android_ASTC/ShaderForgeHost-arm64.apk --destination data/buffer-qualification --prepare-only
# The preparation above captures, compiles three controls and freezes a pending campaign; it does not use ADB.
& $py app/cysf.py unreal-android-campaign-preview data/buffer-qualification/campaign
& $py app/cysf.py unreal-android-campaign-run data/buffer-qualification/campaign --max-items 1
& $py app/cysf.py unreal-android-campaign-export data/buffer-qualification/campaign data/buffer-partial
& $py app/cysf.py unreal-android-campaign-run data/buffer-partial
```

Omit `--prepare-only` to execute all three controls and export the result in one script run. `--capture` can reuse an existing audited Android cook directory. Use a new destination each time; saved campaigns support interruption/retry/resume through the shared campaign operations. If Unreal's local Zen service is unavailable, configure a writable project-local DDC in the private host before capture/compilation; the tool does not silently change the engine cache policy.

To validate a different compatible candidate already compiled in an Unreal experiment:

```powershell
& $py app/cysf.py unreal-android-buffer-validate data/my-experiment --variant VARIANT_ID --apk data/buffer-apk/archive/Android_ASTC/ShaderForgeHost-arm64.apk --compute-plan examples/unreal/buffer-compute-plan.v1.json
```

The SDK operation is `unreal_android_buffer_validate`; MCP uses `op_unreal_android_buffer_validate` with a `parameters` object containing `experiment`, optional `variant`, `apk`, `compute_plan`, optional `android_device` and `worker_timeout`. The low-level `unreal_android_run` also accepts `mode: "buffer"` and `compute_plan` for a single original-only trial. CLI loads it with `--mode buffer --compute-plan FILE`.

The CyUI **Quest / XR** tab offers the declared-input workload, a plan file field, compiled candidate selection, the three-trial validation action and per-case wrong-output/guard columns. The **Campagnes Quest** tab can append `buffer_compute` rows alongside Material and legacy compute rows.

## Evidence and decisions

The host freezes the compiler context, exact engine build, original/candidate source hashes, uncompressed native artifacts, native shader output hashes, APK/library identity and complete compute plan before initializing the device worker. It verifies the plan and candidate transfer hashes, uses a unique owned application output directory and retains per-process logs, Android hardware/firmware/driver identity and before/after telemetry. A timeout, cancellation or missing native acknowledgement is retained as an attempt error.

Each trial stores `compute-plan.json`, `readbacks/buffer-readbacks.json`, per-case `buffer-<id>.bin` and `android-proof.json`. The native plan hash covers the bytes actually read. Python independently recomputes the oracle and checks byte size, case order/coverage, dispatch, guards, per-case verdicts and summary. Candidate trials additionally bind the runtime substitution request, artifact, context, original resident shader and applied count to the compilation. Native `output_hash` is the RHI shader identity assigned from verified compiled code using Unreal's normal `SetHash` convention; it is not an independent GPU bytecode attestation.

`android_buffer_validations` retains the original/candidate/restored evidence under the selected variant. The variant remains `compiled`; it is not automatically authorized for a production cook. A passing original and restored original are mandatory. A wrong candidate is `rejected_outputs`; a failing original/restored oracle is `inconclusive`. Inspection/export independently recheck raw files and the frozen source/compilation request. Mutation of retained inputs, native identities or outputs invalidates the evidence.

Campaign rows use explicit `kind: "buffer_compute"`, one `apk` and inline `compute_plan`. File-based CLI/CyUI rows may instead use `compute_plan_file`, resolved relative to the row file. Scene/XR/probe/tolerance and two-APK fields are rejected for this kind. The campaign snapshot includes the plan beside each experiment; its eight-MiB frozen manifest limit is checked before copying data. Preview counts three launches and `3 * case_count` buffers per pending row. `validation_id` imports a matching earlier assessment with `origin: retained`; fresh trials use `origin: run`.

Memory groups evidence by workload, GPU/driver/Android/engine, APK and input-plan hash. It records `validated_only`, `rejected_host_validation` or `inconclusive`, with no measured wins. Exported datasets include the transformation and its actual validation context. Compilation time, transfers and process wall time do not become kernel GPU timings. This harness deliberately records `benchmarked: false` and `gain_claim: null`.

## Observed qualification

The 2026-11-06 Quest 3 qualification executes three distinct compiled controls: a correct groupshared permutation, a one-bit output error, and a write to `Output[Count]`. With nine declared cases, **nine application trials retain 81 raw buffers**. The correct candidate passes all cases; the wrong-output candidate fails all eight nonempty cases; the guard-writing candidate fails all nine cases, including empty input. Original and restored trials pass. Partial export/resume preserves completed validation IDs and final checksums.

A separate real stdio MCP cycle adds **three fresh trials and 27 buffers**, then verifies validation, transformation memory, retained campaign import, export, task cleanup and independent reopen. The two cycles total 12 processes and 108 buffers, without a performance measurement. The public preparation script also runs against the actual UE compiler without ADB. Local evidence is generated under `data/unreal-quest/buffer-compute-qualification/`, `data/test-work/buffer-mcp-live/` and `data/reports/quest-buffer-compute/`; generated Unreal artifacts are excluded from the source distribution.

The software regression passes **572 tests** (three optional tests skipped, 101 hardware/engine tests deselected), with **62 final buffer/host contract checks** and the separate actual MCP test. Native CyUI screenshots verify the accepted case table, guard rejection and three-row campaign results. These software/UI checks do not add physical GPU coverage beyond the trials described above.
