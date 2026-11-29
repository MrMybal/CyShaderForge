# Declared Unreal compute textures on Android


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-android/textures) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-android/textures)

`FCysfTextureProbeCS` extends the cooked Unreal compute workflow with **R32_UINT Texture2D inputs and explicit mip chains**. Original, compiled candidate and restored original execute in three separate processes using one qualification APK. The validation lifecycle is shared with declared buffers; each resource ABI keeps its own plan, native verifier, workload identity and history records.

This workload targets UE 5.5.4 / Android Vulkan first. It validates the declared texels and integer outputs; it does not imply support for arbitrary Global/Niagara shaders, filtered sampling, floating point textures, texture arrays, UAV texture outputs or other Unreal versions. GPU timing and whole-game performance are separate work.

## Resource contract

| HLSL declaration | Contract |
|---|---|
| `Texture2D<uint> InputTexture` | R32_UINT texture, complete explicitly supplied mip chain, SRV |
| `uint Width`, `Height` | Extent of the selected mip |
| `uint MipLevel` | Explicit mip index passed to `Load` |
| `uint Multiplier`, `Addend`, `XorMask` | Declared per-case uint32 scalar parameters |
| `RWStructuredBuffer<uint> Output` | Row-major selected-mip outputs followed by 64 guard elements |
| `[numthreads(8,8,1)]` | Fixed group dimensions; dispatch `ceil(Width/8), ceil(Height/8), 1` |

For each valid `(x,y)`, `Output[y * Width + x]` equals `((InputTexture.Load(int3(x,y,MipLevel)) * Multiplier + Addend) modulo 2^32) XOR XorMask`. The output allocation is cleared to `0xcdcdcdcd`; all 64 elements after `Width * Height` must retain that sentinel. The oracle is exact, with no configurable numerical tolerance or approximation allowance. Inputs have positive extents; empty-input qualification belongs to the separate buffer workload.

All mip texels are uploaded with the actual RHI row pitch. The native receipt identifies the format, selected extent/mip, dispatch, shader hashes, hardware and plan hash. Candidates preserve resource/parameter ABI, entry point and threadgroup dimensions. They may alter the computation or data reuse, including shared memory, provided all declared outputs and guards remain correct.

## Texture plan v1

The [schema](../cyshaderforge/schemas/unreal-texture-compute-plan-v1.schema.json) defines `CyShaderForge.UnrealTextureComputePlan` v1. Values are literal uint32 integers:

```json
{
  "schemaVersion": 1,
  "kind": "CyShaderForge.UnrealTextureComputePlan",
  "format": "r32_uint",
  "cases": [
    {
      "id": "odd-mip",
      "width": 3,
      "height": 2,
      "mips": [[1, 2, 3, 4, 5, 4294967295], [123]],
      "mip_level": 1,
      "multiplier": 4294967295,
      "addend": 5,
      "xor_mask": 2147483648
    }
  ]
}
```

Limits are 1–16 cases, dimensions 1–256, four MiB for the input file and formatted transfer representation, and 262,144 texels summed across every mip of every case. Mip dimensions are `max(1, base_dimension >> level)`. A full chain ends at 1×1; every level contains exactly its width times height texels, and the selected mip must exist. Rows are tightly packed in the declared arrays. Booleans, float literals, unknown fields and duplicate case-insensitive IDs are rejected. Case IDs contain 1–64 ASCII letters, digits, underscores or hyphens.

The [twelve-case example](../../examples/unreal/texture-compute-plan.v1.json) includes 1×1 maximum-integer input, 17×1 and 1×17, 7×7, 8×8, 9×9, 19×11, odd-sized intermediate mips, a terminal mip, a zero multiplier and overflowing arithmetic. Its seeded values are stored literally. Different data in each mip allows the oracle to detect a candidate reading the preceding mip even when every address remains in bounds.

## Build, prepare and execute

Use the current public harness in a private Unreal source-engine host with the optional cooked-library RHI hook. Rebuild the editor and Android harness after adding its new translation unit. The build script refreshes the UBT source inventory; the receipt also avoids Windows PowerShell 5.1's provider-metadata expansion during JSON serialization.

```powershell
$py = './runtime/python/Scripts/python.exe'
$env:PYTHONPATH = 'app'
$engine = 'D:/UnrealEngine-5.5.4'
$hostProject = 'D:/PrivateHost/ShaderForgeHost.uproject'
powershell -ExecutionPolicy Bypass -File integrations/unreal/build_android.ps1 -Engine $engine -HostProject $hostProject -Destination data/texture-apk
& $py app/scripts/qualify_unreal_android_texture.py --engine $engine --host-project $hostProject --apk data/texture-apk/archive/Android_ASTC/ShaderForgeHost-arm64.apk --destination data/texture-qualification --prepare-only
& $py app/cysf.py unreal-android-campaign-preview data/texture-qualification/campaign
& $py app/cysf.py unreal-android-campaign-run data/texture-qualification/campaign --max-items 1
& $py app/cysf.py unreal-android-campaign-export data/texture-qualification/campaign data/texture-partial
& $py app/cysf.py unreal-android-campaign-run data/texture-partial
```

Preparation captures the exact mobile job, compiles the original and four controls, verifies a matching ABI and distinct native control binaries, then freezes a pending campaign. It does not connect to ADB. Use `--capture` to reuse an audited Android cook directory; omit `--prepare-only` for a complete fresh run and export. Choose a new destination for each preparation; the saved campaign supports the normal retry/resume operations. Configure a working DDC in the private host before capture/compilation.

To validate another compatible compiled candidate directly:

```powershell
& $py app/cysf.py unreal-android-texture-validate data/my-experiment --variant VARIANT_ID --apk data/texture-apk/archive/Android_ASTC/ShaderForgeHost-arm64.apk --compute-plan examples/unreal/texture-compute-plan.v1.json
```

`unreal_android_texture_validate` accepts `experiment`, optional `variant`, `apk`, inline `compute_plan`, optional `android_device` and `worker_timeout`. MCP exposes `op_unreal_android_texture_validate` with the usual `parameters` wrapper. `unreal_android_run` also accepts `mode: "texture"` for one original-only trial; CLI loads the plan using `--compute-plan`. Shader exports require no AI at runtime.

CyUI offers the texture-mip workload in **Quest / XR**, the same declared-resource candidate/plan validation form, and a result table showing extent, mip, wrong outputs and corrupt guards. **Campagnes Quest** can append the current buffer or texture compute selection. Selecting a prepared row restores the matching plan and workload.

## Evidence, campaigns and memory

`android_texture_validations` retains the frozen compiler/source/artifact/APK/input request, original/candidate/restored process proofs, native receipts, raw outputs and assessment. `compute-plan.json` is transferred into the trial's unique owned directory; the native SHA256 covers its actual bytes. Python independently verifies the full plan, format, case order/coverage, selected dimensions/mip/dispatch, buffer byte size, exact oracle, guards and native verdict. Candidate requests additionally verify the runtime artifact/context/original shader binding and applied hook acknowledgement. RHI output hashes use Unreal's compiled-code `SetHash` convention, not an independent GPU bytecode attestation.

A stable passing original and restored original are mandatory. A wrong candidate is `rejected_outputs`; a failing reference is `inconclusive`. Errors, deadlines and cancellation preserve attempts without crediting a partial row. A successful assessment leaves the node compiled; it does not authorize production cook replacement. Inspection/export recheck every retained file and source/compilation request.

Campaign rows require `kind: "texture_compute"`, one `apk` and inline `compute_plan`. File-based CLI/CyUI plans may use `compute_plan_file`, resolved relative to the row file. Scene/XR/probe/tolerance/two-APK fields are rejected. Buffer and texture plan tags cannot be interchanged. The shared campaign ledger, APK deduplication, preview, partial export/resume and explicit retained-evidence import remain unchanged. Preview counts three processes and three times the declared case count per pending texture row.

Hardware and configuration grouping includes GPU, driver, firmware, engine, APK and the exact input/mip plan hash. Memory records correctness/rejection evidence and retains intermediate compilation records when produced; these are not performance wins. Plans, sources, diffs, raw proofs and dataset exports remain traceable. Transfers, uploads/readbacks and process wall time are not kernel timings; `benchmarked` is false and `gain_claim` is null.

## Observed qualification

On 2026-11-06, **UE 5.5.4 / Vulkan / Quest 3 / Adreno 740** executes four distinct compiled controls over twelve declared cases. The correct groupshared permutation passes every case. The one-bit output error fails all twelve; the preceding-mip control fails the four selected nonzero-mip cases while its base-mip cases remain correct; the guard-writing control corrupts one guard in each of twelve cases. All originals and restored originals pass. The campaign retains **144 raw buffers from twelve processes**, using `origin: run` throughout. Export after one row and resume from the copied campaign preserve the completed validation ID.

A separate actual stdio MCP validation adds **three fresh processes and 36 buffers**, then checks memory, explicit retained-campaign import, export, task cleanup and independent reopen. Total new coverage is **15 processes / 180 buffers**. The exported memory evidence has one `validated_only` and three `rejected_host_validation` examples, with zero performance wins. These trials are non-XR and clocks/power are not locked; before/after device telemetry is retained per process.

The regression passes **624 software tests** (four optional skips, 101 hardware/engine deselections), **114 final buffer/texture/host contract checks**, and the separate actual MCP test. Earlier physical buffer and mixed compute/Material exports independently reopen with their previous verdicts. Native CyUI accepted/mip-rejected/guard-rejected and campaign tables are visually checked. The public preparation script runs with the actual Unreal compiler; the Windows PowerShell 5.1 build/receipt fix is exercised against the private host. Local evidence is under `data/unreal-quest/texture-compute-qualification/`, `data/test-work/texture-mcp-live/` and `data/reports/quest-texture-compute/`. Generated engines, compiler captures, APKs and readbacks remain excluded from Git.
