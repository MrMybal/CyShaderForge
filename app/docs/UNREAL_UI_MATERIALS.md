# Existing Unreal projects and UI materials


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal-ui/material-only) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal-ui/material-only)

Verified locally with UE 5.5.4 / D3D12 and Vulkan SM5/SM6 using UIMaterialLab's linear-gradient Material:
the correct control passes three dimensions/tints/game times and the wrong RGB control is rejected on
both RTX 3090 and AMD integrated graphics. The actual MCP trial includes partial export,
session cleanup and resume. The selected non-instanced vertex shader also passes its
correct/wrong/coverage controls on these GPUs. Both Vulkan SM5 and SM6 pass the four-row mixed
pixel/vertex sequence through actual MCP on both GPUs, using the Material-only mode below.
That mode additionally passes a complete D3D12 pixel SDK trial on RTX 3090. These results
concern the selected pixel and vertex shaders and declared cases; additional UI shaders,
temporal behaviors and mobile require their own trials.

The `unreal_scene_v1` replay contract also accepts `rendering.capture_source: "ui_material"`.
It renders a UI-domain Material as a Slate `SImage` through `FWidgetRenderer`, with explicit
image dimensions and RGBA tint for each case. The core, CLI, CyToolsCore MCP/SDK and CyUI
use the same capture, compilation, validation, history and suite operations.

## Prepare a private project copy

Start with a saved project and an engine matching its version. Keep project content private:
scene bundles contain project assets and may include engine assets under Epic's license.
The preparation script copies project inputs and preserves configuration bytes, enabled
plugins and content. It adds the editor connector and, for a blueprint-only project, a small
host module/editor target in the copy. It records input hashes and verifies that original
inputs did not change. Existing destinations and external plugin search directories are
rejected. Vendor required external plugins into a private project first.

```powershell
$py='./runtime/python/Scripts/python.exe'
$engine='G:/UnrealEngine/UE_5.5'
& $py integrations/unreal/prepare_project.py `
  --project D:/Projects/MyGame/MyGame.uproject --engine $engine `
  --destination data/my-game-trial
./integrations/unreal/build.ps1 -Engine $engine `
  -HostProject data/my-game-trial/MyGame.uproject
```

`build.ps1` infers the sole editor target from `Source/*Editor.Target.cs`. Use `-Target`
when the project has multiple editor targets. No installed engine modification is needed
for this editor replay. A source-engine cook hook remains a separate workflow.

## Capture a UI material

Copy `examples/unreal/ui-material-scene-plan.v1.json` and replace its map/material package
paths with saved assets in the private project. UI cases require `id`, `width`, `height`
and four-component `tint` in [0,1]. Set `time_seconds` in [0,3600] on every case to hold the
Slate Material game time at that declared instant in all five phases. Mixed timed/untimed
cases are rejected. Camera transforms/FOV and world renderer flags are
rejected in this profile. Other scene profiles retain their existing camera contract.

For a standalone SImage test, use `examples/unreal/ui-material-only-plan.v1.json` instead:
set `map` to the empty string and `rendering.material_only` to `true`. The connector loads
the target UI Material directly and snapshots its dependencies without loading the target
map or compiling unrelated map materials. This explicit mode still initializes the real
editor RHI and Slate renderer. Its receipt must acknowledge `material_only: true` and
`target_map_loaded: false`. A nonempty map or a world renderer profile is rejected in this
mode. It does not reproduce the widgets or behavior of the project's map. Engine startup
and initial global shader compilation can still dominate a cold run.

```powershell
& $py app/cysf.py unreal-scene-capture data/my-ui-plan.json `
  --engine $engine --host-project data/my-game-trial/MyGame.uproject `
  --backend d3d12 --feature-level sm6 --adapter 0 --worker-timeout 900 --destination data/my-ui-scene
& $py app/cysf.py unreal-jobs data/my-ui-scene/material-capture.json --stage pixel
```

The editor loads the saved map, recompiles the target Material in memory and snapshots
recursive on-disk dependencies, actual compiler jobs, resident shader identities, project
configuration hashes and module identities. It does not save the Material graph.
In material-only mode, the same checks apply to the Material dependency set and the target
map is not loaded. Capture and replay must use the same saved mode and module identities;
recapture after rebuilding the connector.
Absent optional references are retained explicitly in `unresolved_soft_packages`; missing
required dependencies still reject capture. Replay refuses a formerly absent optional
package that has appeared since capture, requiring a fresh context. Such references do not
establish coverage for the unavailable asset or its behavior.
For an ordinary SImage the observed pixel type is `TSlateMaterialShaderPSDefault`; verify
that it appears in the actual inventory instead of assuming catalog membership is execution.
The selected vertex type is `TSlateMaterialShaderVSfalse` (non-instanced). The instanced
vertex type and other registered Slate pixel types need their own exercised scenarios.
Scene capture and fixture operations explicitly accept `feature_level` (`sm5` or `sm6`)
through SDK/MCP, `--feature-level` through the CLI, and CyUI's Vulkan level selector.
D3D12 requires SM6; replay infers its level from the captured shader format.

Use `unreal-capture debug_dump` to import that exact job, `unreal-import` to create its
experiment, `unreal-prepare --scene ...` to provide the source/context to an agent, and
`unreal-propose` to compile proposed HLSL through the original engine compiler context.
The compiler hash of the original must match the resident shader, and binding ABI must
remain identical for substitution.

## Validate and retain

`unreal-scene-validate` renders five phases: original, repeated original, candidate,
deliberately different probe, and restored resident original. Every case must observe
the probe and have stable original/restored pixels. The independent CPU comparator checks
RGBA32F readback bytes against the declared absolute/relative tolerances. Nonfinite values
fail. A valid resource identity without a visible probe is inconclusive.

UI rendering uses a linear RGBA16F target, transparent clear, gamma correction disabled,
color-deficiency correction disabled, and zero widget delta time. The receipt records and
the core verifies this exact `slate_simage_v1` profile. With `time_seconds`, the isolated
worker holds the application clock used for Slate's `WorldTimeSeconds`, sets app/widget
delta to zero, acknowledges game time per readback and restores the clock afterward.
Real-time uniforms are **not frozen**: Time nodes ignoring pause and other real-time effects
still require a separate replay control. Without declared times the legacy profile makes
no temporal-reproducibility claim. Animated output may be inconclusive when references
differ. Full widgets, clipping hierarchies,
retainer boxes, fonts, input states and all CommonUI behavior are outside this SImage trial.

The public qualification script compiles distinct correct/wrong/probe controls from the
observed Slate source, executes a two-row suite, exports after the first row, resumes
from that export, and independently reopens the final export. It also compares original
readbacks between the two independent workers; declared times must reproduce those outputs:

```powershell
& $py app/scripts/qualify_unreal_ui_material.py --scene data/my-ui-scene/scene.json `
  --engine $engine --host-project data/my-game-trial/MyGame.uproject `
  --backend d3d12 --adapter 0 --destination data/my-ui-qualification
# Select the observed non-instanced vertex shader instead:
& $py app/scripts/qualify_unreal_ui_material.py --stage vertex `
  --scene data/my-ui-scene/scene.json --engine $engine `
  --host-project data/my-game-trial/MyGame.uproject `
  --backend d3d12 --adapter 0 --destination data/my-ui-vertex-qualification
```

Use `--resume` with the same arguments after an interruption once `compiled.json` exists.
Completed suite rows remain retained; the saved suite enforces its original GPU selection.

The correct control adds a branch affecting only negative input X, outside the declared
SImage viewport. It is a qualification control, not an optimization recommendation.
The pixel wrong control scales RGB; its separate probe biases red. The vertex wrong
control shifts clip-space Y; its probe shifts clip-space X. Source-anchor changes fail
explicitly. These trials produce no GPU timing or gain claim and do not authorize cook
installation of debug-dump captures. Production integration still requires native cook
capture, source override review, audited recook and representative application validation.

For arbitrary agent proposals, use the same operations directly; batch explicit
experiment/variant/probe/scene rows with `unreal-scene-suite-create` and resume with
`unreal-scene-suite-run`. CyUI's Unreal tab accepts the same UI scene plan and displays
the shared validation reports. See [scene suites](UNREAL_SCENE_SUITES.md).

## Compile several jobs before executing a sequence

Add `--prepare-only` to each pixel/vertex qualification invocation. It compiles the original
and three controls, saves `compiled.json` with the actual variant IDs and stage/backend,
and creates a pending suite without running its GPU trials. `--resume` later runs that
suite. A resume must match the original scene, variants, stage and GPU selection.

To combine both shaders, create an items JSON using the IDs from the two `compiled.json`
files. Paths are relative to that items file. For example, after preparing under
`data/ui-pixel` and `data/ui-vertex`, save this as `data/ui-items.json` and replace the
capitalized IDs:

```json
[
  {"id":"pixel-correct","experiment":"ui-pixel/experiment","scene":"my-ui-scene/scene.json","variant":"PIXEL_CORRECT","probe_variant":"PIXEL_PROBE"},
  {"id":"pixel-wrong","experiment":"ui-pixel/experiment","scene":"my-ui-scene/scene.json","variant":"PIXEL_WRONG","probe_variant":"PIXEL_PROBE"},
  {"id":"vertex-correct","experiment":"ui-vertex/experiment","scene":"my-ui-scene/scene.json","variant":"VERTEX_CORRECT","probe_variant":"VERTEX_PROBE"},
  {"id":"vertex-wrong","experiment":"ui-vertex/experiment","scene":"my-ui-scene/scene.json","variant":"VERTEX_WRONG","probe_variant":"VERTEX_PROBE"}
]
```

```powershell
& $py app/cysf.py unreal-scene-suite-create data/ui-items.json `
  --backend d3d12 --adapter 0 --destination data/ui-combined
& $py app/cysf.py unreal-scene-suite-run data/ui-combined `
  --engine $engine --host-project data/my-game-trial/MyGame.uproject
```

The same `unreal_scene_suite_create/run/export` operations are exposed through CyToolsCore
MCP/SDK and CyUI's scene-suite tab. Each row has its own five-phase isolated process and
retained verdict. A suite uses one exact engine build/backend/configuration; do not mix
D3D12 and Vulkan captures in one suite. Export/reopen does not require another compilation.

## Diagnose an editor timeout

A native editor timeout retains its CyToolsCore `Timeout` code and the original worker
details. `technicalDetails.native_diagnostic` adds the engine-log path, a bounded sample
hash, observed compiler jobs and a phase hint. Only whitelisted compiler identifiers and
durations are extracted; arbitrary project log lines and configuration contents are not
copied into the error. Compiler wall times are **not GPU execution timings**. A phase hint
or output-file presence never establishes successful shader execution. Inspect retained
logs locally, correct the cause and resume or recapture with a suitable worker timeout.
