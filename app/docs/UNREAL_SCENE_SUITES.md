# Resumable Unreal scene validation suites


[Current user manual · English](../../Documentation/Documentation.html#/en/campaigns/desktop) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/campaigns/desktop)

A scene suite runs explicit compiled shader variants against their declared scene bundles. Each row retains its own original/candidate/coverage-probe evidence. It does not infer test coverage from the engine's shader catalog, claim a speedup, or install a cook override.

## Prepare rows

Compile the original, candidate, and deliberately different probe first. The experiment must reproduce the scene's resident shader hash and preserve the original resource-binding ABI. A suite uses one exact engine build, one backend, and one requested adapter index. It contains up to sixteen rows and two GiB of initial snapshots.

Copy [scene-suite.v1.json](../../examples/unreal/scene-suite.v1.json), replace its variant IDs and paths, then create a suite. Paths in the JSON file are resolved relative to that file; the MCP/SDK operations take resolved paths.

```powershell
$py='./runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-scene-suite-create examples/unreal/my-suite.json --destination data/my-suite --backend d3d12 --adapter 0
& $py app/cysf.py unreal-scene-suite-run data/my-suite --engine C:/UnrealEngine/UE_5.5 --host-project C:/Projects/MyHost/ShaderForgeHost.uproject --max-items 1
& $py app/cysf.py unreal-scene-suite-inspect data/my-suite
& $py app/cysf.py unreal-scene-suite-run data/my-suite --engine C:/UnrealEngine/UE_5.5 --host-project C:/Projects/MyHost/ShaderForgeHost.uproject
& $py app/cysf.py unreal-scene-suite-export data/my-suite data/my-suite-export
```

Creation copies the experiments and scenes into the suite. Its input directories may subsequently disappear. `plan.json` records immutable row/source/context/scene identities and the requested GPU configuration. `suite.json` records resumable row states and attempts. Candidate, reference, and probe sources/artifacts remain in each row's experiment; native GPU readbacks are retained beside their validation requests.

## Resume, cancel, and interpret

`--max-items` limits newly attempted rows. Completed `passed`, `rejected_outputs`, and `inconclusive` rows are skipped on resume. Technical errors remain `error` and require `--retry-errors`. Interrupted attempts are preserved before a new attempt; cancellation leaves the current row resumable. The ordinary CyToolsCore cancellation and worker deadlines apply. A suite lock prevents two runners from modifying the same suite concurrently.

An invisible probe or unstable original remains inconclusive. A visible incorrect candidate remains rejected. `finished` means every explicitly listed row has a terminal validation decision; it does not mean every candidate passed. Counts and retained records expose those decisions separately. Evidence is grouped by actual GPU/driver/backend/engine configuration, so a changed driver or device is not silently merged with the previous configuration.

Inspection recomputes the underlying scene verdicts and checks each suite decision against the exact retained validation, source, probe, scene, adapter request, and hardware identity. Invented verdicts, duplicate credited validations, changed scenes, and modified readbacks are rejected.

## CyToolsCore and CyUI

The operations are `unreal_scene_suite_create`, `unreal_scene_suite_run`, `unreal_scene_suite_inspect`, and `unreal_scene_suite_export`. MCP exposes them as `op_...` with the normal `parameters` object. Export to a persistent directory before `cy_finish_task`; the exported suite can be resumed after the original temporary workspace is deleted.

CyUI includes a **Scènes en lot** tab for creating, opening, running, resuming, and exporting suites. Selecting a row loads its experiment, selected variant, scene, and probe into the existing Unreal comparison view. The engine and host are runtime inputs, while backend/adapter are fixed in the suite's creation plan.

SQLite snapshots use the database backup API while the experiment writer lock is held, preserving committed WAL pages. After a moved experiment receives new validation records, its saved path anchor follows the current bundle so a later export can be resumed again. Original request files remain retained audit data.

Resuming an exported suite first verifies its current checksum manifest. Before writing new attempts, it preserves that manifest under `export-receipts/` and removes the current `checksums.json`; this distinguishes a working suite from its earlier export snapshot. Export again to obtain a fresh manifest for the new state. Suite export also locks the individual experiment writers while copying their files and backing up their databases.

## Executed qualification

The development qualification ran 361 CPU/transport tests successfully, including sixteen synthetic suite tests for partial execution, export/repeated resume, cancellation, interrupted attempts, explicit error retry, forged verdicts, duplicate validation credit, changed readbacks, hardware grouping, committed WAL pages, export checksums, size bounds, and writer locks.

A real MCP test then ran under UE 5.5.4 / D3D12 on AMD Radeon(TM) integrated graphics, driver 32.0.21030.2001. It captured a fresh surface fixture, ran one correct row, exported the partial suite, cleaned up its temporary session, resumed the export, rejected an incorrect row, and classified an off-object camera as inconclusive. All three rows retained exactly one attempt. The final run passed in 65.48 seconds with 35 new RGBA32F readbacks and an independently verified completed export. The earlier successful development run took 60.40 seconds; these are test wall times, not GPU benchmark results.

CyUI's new tab was launched with the qualified completed export and visually inspected, including the actual hardware/driver and three distinct decisions. Click-by-click automation of every new control was not performed. No new shader family, Vulkan RHI qualification, cook substitution, or performance improvement is inferred from this suite test.

To repeat the actual MCP test, set `CYSF_UNREAL_TEST=1`, `CYSF_UE_ENGINE` to the engine directory, optionally `CYSF_UE_HOST` to the built host project, and `CYSF_SCENE_SUITE_FIXTURE` to a retained standard surface experiment containing compiled correct/probe/incorrect variants and prior scene validations. Then run `app/tests/test_unreal_scene_suite_mcp.py`. The test obtains a fresh native fixture rather than editing old host-environment fingerprints. Other scenarios need their own fixtures and qualified experiments.
