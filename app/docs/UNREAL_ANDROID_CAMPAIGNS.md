# Prepared Unreal Android / Quest campaigns


[Current user manual · English](../../Documentation/Documentation.html#/en/campaigns/android) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/campaigns/android)

A campaign separates shader preparation from headset trials. Compile the original and candidates first, then collect up to sixteen explicit rows. Campaign execution uses retained binaries/APKs and never invokes Unreal's compiler or cooks an APK. Four validation adapters can be mixed in the same ordered, resumable ledger:

| Row kind | Supported context | Trials and oracle |
|---|---|---|
| `material_scene` (default for existing rows) | Cooked mobile Material / Mesh Material vertex and pixel, including controlled BasePass and HDR post-process fixtures | One APK, original → candidate → visible coverage probe → restored original, repeated declared camera cases |
| `global_compute` | Captured `FCysfRuntimeProbeCS` Global compute shader in `SF_VULKAN_ES31_ANDROID` | Original APK → candidate APK, independent integer CPU oracle and 64 guard elements at each of seven sizes |
| `buffer_compute` | Captured `FCysfBufferProbeCS` with declared uint32 input arrays and scalar parameters | One APK, original → candidate → restored original, 1–16 exact CPU-oracle cases with 64 guards |
| `texture_compute` | Captured `FCysfTextureProbeCS` with declared R32_UINT Texture2D mip chains and scalar parameters | One APK, original → candidate → restored original, explicit selected-mip CPU oracle and 64 output guards |

The compute adapter covers the declared qualification shader and ABI. Arbitrary Global compute resources, Niagara, other shader stages, arbitrary game scenes, standalone Vulkan jobs and production cook changes require their respective workload adapters/qualification. Catalog membership does not establish execution coverage. Campaigns perform correctness qualification, with no shader or whole-game speedup claim.

## Prepare inputs

The existing compiler operations and **Lots Unreal** interface prepare shader jobs. For the controlled mobile fixtures, `app/scripts/qualify_unreal_android_material.py --prepare-only` also compiles the correct, incorrect and probe controls and saves their IDs in `compiled.json`. Those transformations are test controls, not optimization proposals. A campaign may reference arbitrary compatible compiled candidates, not just these controls.

Copy [android-campaign.v1.json](../../examples/unreal/android-campaign.v1.json) and replace its example paths and variant IDs. One row names one candidate and the inputs required by its adapter. A [mixed example](../../examples/unreal/android-mixed-campaign.v1.json) includes compute and Material rows. Add separate rows for other shaders, candidates, materials or rendering profiles. Each APK must be a standalone embedded-data ARM64 Development qualification package under `org.cyshaderforge.*`. Material substitution requires the runtime hook; controlled compute uses ordinary separately cooked original/candidate APKs with matching native harness libraries. All rows use one exact captured engine build. Different APKs are allowed and remain distinct configurations.

All rows require `id`, `experiment` and `variant`. IDs are unique, 1–64 ASCII letters/digits/underscores/hyphens. The [row schema](../cyshaderforge/schemas/unreal-android-campaign-items-v1.schema.json) defines the conditional contracts.

- A `material_scene` row also requires `probe_variant`, `apk`, `map` and `material`. Optional fields are `xr` (false), `channel_tolerance` (1), `probe_min_pixels` (16) and `scene_plan`. Nested camera plans undergo complete [AndroidScenePlan validation](UNREAL_ANDROID_SCENARIOS.md). Omitting `kind` preserves the original Material contract.
- A `global_compute` row requires explicit `kind: "global_compute"`, `baseline_apk` and `candidate_apk`. Scene maps, materials, probes, camera plans, XR and numerical-tolerance fields are rejected for compute. Sizes are fixed to **0, 1, 63, 64, 65, 257 and 4097**, with exact uint32 outputs and **64 guards** per case; this workload cannot silently reuse a camera plan or relax its oracle.
- A `buffer_compute` row requires `apk` and inline `compute_plan` following [UnrealBufferComputePlan v1](UNREAL_ANDROID_BUFFERS.md). Camera/scene/probe/XR/tolerance and two-APK fields are rejected. Its original and restored original must both pass; a failing reference is inconclusive. The native runtime-library hook must be compiled into the APK.
- A `texture_compute` row uses the same three-trial lifecycle with [UnrealTextureComputePlan v1](UNREAL_ANDROID_TEXTURES.md), complete literal mip chains, explicit mip selection and exact integer outputs. It rejects the same unrelated options and cannot silently accept a buffer plan.
- All kinds may specify `validation_id` to explicitly import an independently verified earlier result. Without it, rows remain pending even if their experiments contain past validations.

CLI/CyUI row files may use `scene_plan_file` or `compute_plan_file` instead of the corresponding inline plan. Paths are relative to the row file. The file loader resolves paths and inlines the plan before submission. SDK/MCP calls supply resolved paths and the inline object; file-loader aliases are not operation parameters.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-campaign-create examples/unreal/my-android-campaign.json --destination data/my-quest-campaign
# The preparation above does not connect to the headset.
& $py app/cysf.py unreal-android-campaign-run data/my-quest-campaign --max-items 1
& $py app/cysf.py unreal-android-campaign-inspect data/my-quest-campaign
& $py app/cysf.py unreal-android-campaign-run data/my-quest-campaign
& $py app/cysf.py unreal-android-campaign-export data/my-quest-campaign data/my-quest-campaign-export
```

An empty `--android-device` requires exactly one authorized ADB device. `--worker-timeout` bounds each isolated application worker (default 180 seconds), not the whole campaign. Wear the headset when the scenario requires it; `xr: true` still requires a real active OpenXR session. Campaign automation does not bypass headset presence or manufacture VR focus.

## Frozen inputs, persistence and resume

Creation verifies compilation, mobile format, resource ABI and applicable probe/input identity before making snapshots. Post-process rows require a declared HDR camera plan. Initial snapshots are limited to eight GiB; the frozen plan is limited to eight MiB and checked before copying data. Experiments are copied using SQLite backups under their writer locks. APKs are copied once per SHA256. The original input directories may subsequently disappear.

`plan.json` freezes row selections, compiled original/candidate/probe identities, APK/native-library identity, maps/materials, comparison limits, XR and camera/rendering plans. `campaign.json` references the plan's hash and stores row states and ordered attempts. Raw images, native receipts, process errors and assessments stay inside each row's experiment. Camera plan files beside those snapshots are available for opening an individual row in CyUI.

Rows start `pending`. `--max-items` limits newly attempted rows in the recorded order. Completed `passed`, `rejected_outputs` and `inconclusive` rows are preserved. An invisible probe or unstable reference is inconclusive, even if candidate pixels differ. `finished` means every row has a terminal validation decision; rejected and inconclusive rows are not successful candidates.

Technical errors remain `error`; retry them explicitly with `--retry-errors`. Ordinary row errors are retained while later pending rows proceed. Worker timeouts stop the current run and retain an error; cancellation retains a cancelled attempt and leaves the row pending. A later run records an abandoned `running` attempt as interrupted before restarting the entire row (four Material, three declared-compute or two legacy-compute processes). No partially completed row is credited as validated. A campaign writer lock prevents concurrent runners on the same campaign; the existing device/application leases still protect physical trials.

Inspection re-verifies the retained experiment evidence, APK hashes, compiled identities, complete request and verdict. Export includes APKs, SQLite backups, raw evidence and a file checksum manifest. Exported campaigns can be inspected or resumed after MCP workspace cleanup. Before a resumed export is changed, its checksum manifest is verified and archived as a receipt.

## Earlier results versus new trials

By default, an existing validation in an input experiment does **not** finish a campaign row. To reuse a specific result, explicitly set `validation_id` to its retained Android validation ID for the selected adapter. Its full request must match: compiled identities and APKs, plus scene settings or the compute oracle contract. Compute imports also recheck the exact passing original reference linked from the candidate, both native shader hashes, the APK pair, matching hardware and native harness. A changed plan cannot reuse the old verdict.

Such attempts are labelled **`origin: retained`** and keep the evidence creation time. New runs use **`origin: run`**. Running an entirely retained/completed campaign does not initialize a device worker. Imported evidence remains evidence of the earlier physical trial; it is never reported as a fresh headset measurement.

Results are grouped by actual GPU/driver/Android/engine identity and adapter configuration: APK/map/camera/rendering/XR/comparison settings for scenes, or the exact APK pair and integer oracle/count/guard contract for compute. Shader selections remain explicit per row. Different devices, firmware, drivers or profiles are not silently combined. `benchmarked` remains false, `gain_claim` remains null, and transformation memory receives correctness evidence rather than performance wins.

## CyToolsCore and CyUI

The operations are `unreal_android_campaign_create`, `unreal_android_campaign_run`, `unreal_android_campaign_inspect` and `unreal_android_campaign_export`; MCP exposes the usual `op_...` wrappers with a `parameters` object. `run` requires only the campaign and optional device/timeout/run limits, with no engine installation or compiler host argument. Export to a durable directory before `cy_finish_task` removes a temporary workspace.

The CyUI **Campagnes Quest** tab can load/edit row JSON, append a current compiled Material candidate/probe, a legacy Global compute selection with its two APKs, or a declared buffer/texture selection with one APK and its input plan. It prepares snapshots, opens/verifies, runs/resumes, retries errors and exports. The shared **Stop** button cancels the active job. The table shows each shader/stage, case count, state, attempt count and evidence origin. Selecting a row opens its experiment and latest assessment in the existing Quest panels; preparation and trials stay available through the same CLI/SDK operations.

## Preview the next run without the headset

`unreal_android_campaign_preview` verifies the same frozen APKs, compiled inputs and evidence as inspection, then applies the runner's pending/interrupted/error-retry selection and `max_items` limit. It does not initialize ADB, launch an application, compile or add an attempt. A writer lock prevents previewing an actively modified campaign; ordinary lock files may be created, while the ledger and exported checksum manifest remain unchanged.

```powershell
& $py app/cysf.py unreal-android-campaign-preview data/my-quest-campaign --max-items 2
& $py app/cysf.py unreal-android-campaign-preview data/my-quest-campaign --retry-errors
```

MCP/SDK uses `unreal_android_campaign_preview` with `campaign`, optional `max_items` and `retry_errors`. CyUI exposes **Preview next run** and a collapsible ordered row plan. The preview records the plan hash and canonical ledger-state hash, selected/deferred row IDs, skipped terminal/error rows, process roles, declared case counts, planned readbacks, required APK identities/bytes and whether any selected row requests XR. Starting a run clears the displayed cached preview; the runner independently re-verifies its inputs. Previewing is optional and does not introduce an approval step.

For the six-row controlled qualification, a full pending preview contains **20 application launches, 284 readbacks and four unique APKs**: four Material rows with eight camera cases, and two compute rows with seven sizes. `planned_readbacks` counts raw reference/repeat images or compute buffers, not benchmark samples. Counts describe a complete attempt at the selected rows; cancellation, a timeout or technical errors can stop earlier. APK sizes do not predict transfer time or installations because the worker checks the actually installed APK before each process.

`inputs_verified: true` means local snapshots and retained evidence passed verification. `device_checked: false` explicitly means that connection, headset presence, XR focus, battery/thermal conditions and runtime coverage have not been checked by this operation. No duration or speedup estimate is produced. An interrupted row is listed as runnable, but only a real run records its abandoned attempt as interrupted and starts a new attempt.

## Qualification boundary

Software tests exercise compilation preflight, mixed sequential two-role/four-role execution with synthetic readbacks, correct/rejected/inconclusive verdicts, partial runs, portable export/resume after input cleanup, timeout/cancellation/interruption, explicit retries, changed evidence, APK deduplication and hardware configuration separation. These tests do not execute a physical GPU.

The opt-in `test_unreal_android_campaign_mcp.py` uses actual previously qualified pixel/vertex Quest proofs (and controlled compute proofs when `CYSF_ANDROID_CAMPAIGN_COMPUTE_FIXTURE` is set) to exercise the real MCP create/run/inspect/export/cleanup/reopen lifecycle. It intentionally supplies an impossible ADB selector to prove that retained terminal rows do not start device workers. This is an offline lifecycle check, not a new sequential campaign run on the headset. The original offline test does not qualify a fresh physical campaign; the subsequent controlled physical result is recorded below. Further scene/stage/device coverage still requires separate qualification. Existing raw GPU timestamp samples remain scoped to their original trials and are not promoted to measured gains.


The 2026-11-06 orchestration qualification passed **488 software tests**, **43 final contract checks**, and **one real MCP lifecycle test**. The MCP campaign explicitly imported four existing Quest 3 / UE 5.5.4 proofs: correct and incorrect pixel candidates, then correct and incorrect vertex candidates, each with eight declared cases. Results were two accepted and two rejected rows, one shared APK, two distinct scene configurations, and zero newly launched device trials. Memory retained two `validated_only` and two `rejected_host_validation` examples with zero performance wins. Native CyUI smoke checks covered both the preparation form and the four-row results table. Gitleaks found no secrets in the 999-file public source snapshot. That initial milestone did not qualify a fresh physical campaign run.


## Compute evidence and backward compatibility

New compute validations retain a hashed `request.json` beside each original/candidate proof. It binds the compiler context, engine, source/artifact/native output identities for both variants, both APK/native library identities and the exact oracle/count/guard contract. The candidate links the specific passing original validation ID; missing/ambiguous/failed references, changed hardware or harnesses are rejected during independent inspection. Reference oracle failure is a technical row error, not a rejection attributed to the candidate.

Earlier compute validations without the new request file remain readable. Their raw outputs/native hashes, passing reference link, hardware and harness agreement are independently rechecked. Importing those records into a campaign additionally requires both observed APK identities to match the frozen APK pair. Existing Material-only campaign plans and configuration IDs remain verifiable without migration. APK copies are deduplicated by SHA256 across both adapters.

The SDK/MCP uses the same conditional row schema as the CLI. CyToolsCore defaults for scene settings are applied only to Material rows. Native CyUI shows seven CPU-oracle cases and guard failures for compute proofs, and the declared camera cases for Material proofs.


The subsequent mixed-adapter milestone passes **514 software tests**, **66 final contract checks** and **one real stdio MCP lifecycle test**. Six explicitly retained Quest 3 / UE 5.5.4 rows include correct/incorrect pixel, vertex and controlled Global compute proofs: three passed, three rejected, four unique APKs and four separate observed scene/APK configurations. The mixed MCP test performs export, task cleanup, reopen and memory export with an impossible device selector; **no new headset trial** is credited. Memory contains three `validated_only` and three `rejected_host_validation` examples with zero performance wins. Existing Material-only exported campaign configuration IDs remain unchanged. Native CyUI preparation, mixed results and seven-case compute rejection panels are visually checked. That offline milestone did not qualify a fresh physical mixed campaign or arbitrary Global compute workloads.


## Fresh physical campaign and launch-preview qualification

The subsequent launch milestone executes the same six prepared controls **on Quest 3 / Adreno 740, UE 5.5.4, Vulkan**, with new `origin: run` attempts. The order is controlled Global compute correct, pixel correct, vertex correct, Global compute incorrect, pixel incorrect, vertex incorrect. It launches **20 application processes**, retains **256 images and 28 compute buffers**, and finishes with **three accepted and three rejected** candidates. Both correct Material candidates have zero BGRA8 channel error; the correct compute candidate passes every integer/guard case. The wrong compute fails six nonempty sizes while its empty-input guard case remains correct; both wrong Materials fail all eight camera cases. All image references/probes/restorations are verified.

After the first two accepted rows, the campaign is exported and execution resumes from that exported copy. The first two validation IDs are preserved, the remaining rows execute once, and the final export reopens with matching file hashes. New proof IDs and compute-reference IDs are checked against the historical input snapshots to ensure earlier evidence was not credited as a new trial. Six APK installations are observed across twenty process launches; APK checks and transfers remain outside any GPU capture time.

This is a **non-XR controlled fixture qualification**, with no shader compilation during execution. It does not qualify arbitrary Global resources, all Unreal shader families, new scenes, stereo/XR profiles or whole-game performance. The 1,792 retained capture GPU intervals include 248 unstable series out of 256; `benchmarked` remains false and memory credits zero performance wins. Full before/after Android power/battery/thermal conditions and exact APK/compiler identities are retained.

The software regression passes **524 tests**, with **63 final contract checks** and **one actual stdio MCP preview/export/cleanup/reopen test**. The preview test uses an unavailable ADB executable and preserves all pending ledger states, proving that preview does not start a device worker. CyUI pending-run previews and fresh result tables are checked natively. The local report is `data/reports/quest-campaign-launch/VALIDATION.md`.

## Declared-input buffer extension

The third adapter, [`buffer_compute`](UNREAL_ANDROID_BUFFERS.md), runs declared uint32 SRV inputs and scalar cases through `FCysfBufferProbeCS` in one APK. A fresh three-row campaign on the same Quest 3 / UE 5.5.4 configuration accepts a distinct groupshared implementation, rejects a wrong-output implementation and rejects a guard-writing implementation. Nine application trials retain 81 buffers over nine declared cases, including empty inputs, overflow and partial workgroups. After one row, export/resume preserves its verdict and finishes the remaining controls. A separate actual MCP cycle adds three trials and 27 buffers, then checks memory, retained import, export, cleanup and reopen. Memory credits zero performance wins.

The regression passes 572 software tests, 62 targeted buffer/host checks and the separate actual MCP test; the public preparation script and native CyUI results are verified. This extends the declared data contract, with no general Global/Niagara resource or performance claim. Earlier Material and two-APK compute exports remain readable.

## Declared texture-mip extension

The fourth adapter, [`texture_compute`](UNREAL_ANDROID_TEXTURES.md), adds full R32_UINT Texture2D mip inputs and explicit mip selection to the shared three-process lifecycle. A fresh twelve-case Quest 3 campaign accepts a distinct groupshared candidate and rejects wrong-output, preceding-mip and guard-writing candidates. Twelve campaign processes retain 144 buffers; a separate actual MCP cycle adds three processes and 36 buffers, then verifies memory/export/cleanup/reopen. Partial export/resume preserves completed verdicts, and earlier physical buffer and mixed Material/compute exports still reopen with unchanged results.

This extension passes 624 software tests, 114 targeted contracts and the separate actual MCP test. Native CyUI shows mip extents and each rejection; memory credits no performance wins. The new declared texture ABI does not establish filtered/float/general Unreal shader or whole-game performance coverage.
