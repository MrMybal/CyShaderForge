# Differential tests of generated Unreal Material evaluation


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-materials/differential) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-materials/differential)

`app/scripts/prepare_unreal_material_replay.py` builds a portable v2 project from
one verified native pixel capture. It preserves the generated
`CalcPixelMaterialInputs` function and its helpers, gives both versions identical
inputs, and exposes the Material attributes as a structured GPU output. The
existing CyToolsCore SDK/MCP operations run, propose, inspect and export handle the
resulting bundle; no LLM service is needed inside the exported shader.

This adapter targets the non-Substrate UE 5.5 HLSL layout. It is a qualification
step for the Material computation. It does not replay the complete native base
pass, native lighting, skinning, scene textures, MSAA or multiview rendering.
Equality on the recorded inputs does not prove equality for all possible inputs.
Native compilation and resource ABI checks should also be performed before
considering an override. The normal cook guards continue to apply.

## Create a replay

Build `cysf-spirv-inspect` in the desktop CMake build. It reads SPIR-V descriptor
and block layouts without opening a graphics device. Then select an actual pixel
job from an Android target capture, as described in [the asset audit](UNREAL_ASSET_AUDIT.md):

```powershell
runtime/python/Scripts/python.exe app/scripts/prepare_unreal_material_replay.py --capture C:/Trials/mobile-materials/captures/CONTEXT/capture.json --destination C:/Trials/replay
runtime/python/Scripts/cysf.exe run C:/Trials/replay/project.cysf.json --backend vulkan --execution-target android
```

Use a new destination. Source, compiler diagnostics, SPIR-V reflection, fixtures
and capture provenance remain in that directory. Supply a candidate through
`prepare`/`propose` from the calling MCP/SDK agent, or the ordinary candidate CLI.
Retain and export the experiment before its workspace is cleaned up.

The project's `integration` metadata preserves the verified capture context ID,
native source/capture hashes, target shader format and captured
`MATERIAL_LWC_ENABLED` value. An absent define is recorded as unknown, never
assumed enabled or disabled. This metadata survives ordinary project snapshots
and exports. LWC helper types may still appear in common generated source when
Material LWC is disabled; inspect the captured define and compiled operations
before proposing a change. Do not re-enable LWC or assume zero world tiles during
an optimization when the project explicitly targets float-precision materials.

## Inputs and comparisons

The replay keeps its four seeded input sets unchanged and adds up to four
domain edge sets (`--edge-cases`, default 4): zero, one, alternating ±1 and
large preshader values, constant/checkerboard/gradient textures, a back face
and a large game time. A Material whose own math is undefined on one of these
sets (for example `log(0)`) rejects its reference under the `reject` policy;
rerun with fewer edge sets and record the reason. `replay-origin.json` lists the
selected edge sets.

For a targeted HLSL function, use a small wrapper with explicit input resources
and parameters. Run the original and the candidate against the same texture
bytes, mip levels, sampler settings, coordinates and constants. Record every
return value and `out`/`inout` value in floating-point targets or UAVs, then compare
their numeric components. Texture pixels can be generated examples; extracting
live game resources is not required for these function tests. A screenshot or a
scene image comparison is not the equivalence oracle.

Keep the function signature, caller, resource bindings and precision declarations
unchanged while testing its body. Use a pixel wrapper when implicit texture
derivatives matter. Include contrasting mip levels, gradients, checkerboards,
seeded noise, constant textures, alpha thresholds and valid HDR inputs, together
with parameter cases that exercise early returns, bounds, animation and masking.
For encoded data textures or normal maps, generate values that respect their
declared encoding. A nonfinite original output fails reference creation under
the `reject` policy; do not treat two invalid results as a matching reference.

Use `comparison: {"absolute": 0, "relative": 0, "nonfinite": "reject"}` when exact
numeric equality is required. Preserve the original minimum-precision uses in
`constraints.preserved_precision_uses` with `allow_precision_change: false`.
Include a deliberately wrong function output to verify rejection. The ordinary
SDK/MCP experiment saves the source graph, per-case output buffers, component
errors, compiler settings and GPU identity. Additional texture/parameter cases
can expose an error missed by an earlier matching set; retain both records.

The four default cases each rasterize a 16x16 grid. They vary UV footprints,
texture data, distinct preshader components, vertex color, facing, surface
orientation and view time. The camera vector stays fixed. These fixtures are synthetic; the
script does not extract the game's actual texture pixels or evaluate its runtime
preshader bytecode. Case IDs and every binary input remain in the project.

Engine uniform buffers are adapted into controlled globals. The Material
preshader remains a declared constant buffer. ResolvedView and relevant view,
primitive and transform fields are initialized explicitly. Unmodeled globals
retain zero values. Read-only texture and sampler bindings are discovered from
compiled SPIR-V. Subpass inputs can be adapted to explicit controlled texture
loads; these adaptations are recorded and do not reproduce an actual Vulkan
subpass. Unadapted resources fail preparation rather than being silently omitted.

The UAV records base color, opacity, emissive color, opacity mask, normal,
roughness, tangent, metallic, subsurface data, refraction, specular, AO, anisotropy,
pixel depth offset, surface thickness, displacement, shading model, the non-Substrate
placeholder and the resulting world normal/reflection state. The frame attachment
is compared too. Absolute and relative tolerances are zero; nonfinite values are
rejected during candidate comparison. Inspect baseline outputs for finite values
and expand fixtures for each material's relevant branches before qualification.

Original precision declarations and approximate intrinsic calls are recorded as
bounded allowances. They do not grant new precision changes or approximations.
A binary-identical candidate is an intermediate step with no performance gain.
The small default workload primarily checks correctness; its timestamps are not
representative of a full game and cannot justify a game-level performance claim.

## Separate emissive/opacity performance workload

After validating all attributes, a separate projection can measure the Material's
emissive/opacity calculation without the ten attribute-buffer writes per pixel.
Use active input cases: a zero emissive result can hide the calculation you are
trying to measure. Expand the synthetic inputs before accepting an optimization;
four matching cases do not establish general numerical equivalence.

```powershell
runtime/python/Scripts/python.exe app/scripts/prepare_unreal_material_projection.py --project C:/Trials/replay/project.cysf.json --candidate C:/Trials/replay/candidate.hlsl --destination C:/Trials/emissive --cases input-1 input-2 --benchmark-cases input-1 input-2 --width 128 --height 128 --budget-mib 32 --plan-only
```

The plan prints a conservative storage estimate for one original/candidate trial
and creates no files. Remove `--plan-only` to prepare the bundle, then use the
ordinary SDK/MCP `run` and `propose` operations. Preparation itself does not run a
GPU or validate either shader. It copies only declared source dependencies and
selected inputs, requires a new destination outside the input bundle, preserves
comparison/precision constraints, and refuses an over-budget plan before writing.
The estimate covers the experiment once; additional variants or full-history
exports need their own budget. It is an estimate, not an enforced disk quota.

The projection replaces only the known replay wrapper, retains generated native
Material functions, and outputs float32 EmissiveColor/Opacity. Unused Material
attributes may be optimized out, so these timings describe that projection only.
They do not qualify the full native Material, scene or game. Keep the full-attribute
qualification, projected workload, source identities and native compile evidence
linked, including rejected inputs and raw GPU samples. Do not duplicate a complete
experiment merely to write a summary report.

## Integration

Do not install the replay wrapper into an Unreal shader. Transfer only the tested
transformation into the original native capture, preserve the rest of that source,
then use `unreal_propose` to compile with its exact Unreal context and check binding
compatibility. An accepted replay and a successful native compile are distinct
evidence. Keep their IDs linked in the report. Cook and representative scene
qualification remain subsequent checks before distributing an optimized build.

## Native compilation batches

The `unreal_compile_batch` CyToolsCore SDK/MCP operation and
`cysf unreal-compile-batch PLAN.json --engine ENGINE --host-project PROJECT --destination NEW_DIRECTORY`
snapshot the verified captures and candidates, compile them in one native process
and compare resource ABI per job. `assessment.json` records the result; compilation
does not grant output validation or cook eligibility.

The Editor commandlet also accepts `-Action=CompileBatch -Source=PLAN.json
-Destination=NEW_DIRECTORY`. A plan contains `schemaVersion: 1` and 1–128 `jobs`,
each with a distinct `id`, an absolute verified `capture` directory and an absolute
`candidate` HLSL path. IDs contain letters, digits, underscores or hyphens.
Plans are bounded to 16 MiB and candidates to 2 MiB. For example:

```json
{
  "schemaVersion": 1,
  "jobs": [
    {"id": "material-01", "capture": "C:/Trials/capture", "candidate": "C:/Trials/candidate.hlsl"}
  ]
}
```

Run the commandlet with `-nullrhi -unattended -nop4 -nowrite`. Each job compiles
the capture's original source and the candidate with the exact native compiler
context. `compile-batch.json` records progress and separate errors. Each successful
side retains its `compilation.json` and RHI artifact. Compare the original and
candidate `bindings` dictionaries before accepting ABI compatibility. A completed
batch can contain rejected jobs; completion alone is not success. These native
compilation records remain separate from the validated GPU experiment graph.
