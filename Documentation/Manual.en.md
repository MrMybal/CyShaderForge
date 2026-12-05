# Use the assistant, CLI and MCP

## One operation catalogue {#operations}

The desktop, CLI and CyMCPSDK transports share 79 operations, including 16 desktop controls. Discover the actual parameter schemas instead of constructing tool arguments from labels:

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation desktop_run
& $py app/cysf.py invoke unreal_workloads
```

## Integrated assistant {#chat}

In **Assistant**, select a tool-capable API provider or Ollama and configure its model. Enable changes for a message when you intend writes. The assistant can switch tabs, open projects/experiments, edit drafts, save revisions and start/display/cancel jobs through the application controls.

For a running Unreal editor, supply the configuration exported by CyUEMCPSDK in **Configuration MCP Unreal** or `--unreal-mcp-config`. The selected editor's tools appear in category `editor` (`editor_` with the legacy full catalogue). This connection is distinct from the standalone GPU workers and needs the corresponding editor running.

## Connect an external MCP client {#mcp}

Launch `CyShaderForge.exe --mcp-port 8766`. In the default **Free** profile connect to `http://127.0.0.1:8766/mcp` without a token. Registered operations are available without extra confirmation. The listener binds to loopback and validates arguments in every profile. `/.well-known/cymcp` publishes discovery metadata, including token requirements.

To require a token and identity permissions, set `CYSF_MCP_TOKEN` and launch with `--mcp-profile protected_access`. Explicit profile choices are saved per data directory. The profiles are `free` (no token or operation restrictions), `local_controlled` (operation permissions without a token), `token_only` (token without operation restrictions) and `protected_access` (both). Inspect the selected configuration before connecting.

The standalone stdio server starts with `runtime/python/Scripts/python.exe app/tool.py --data-dir data/mcp mcp`. Adapt `app/mcp.example.json` to absolute paths in your installation. The CLI can connect to an open window through `--connect http://127.0.0.1:8766/v1`.

## Follow the job lifecycle {#jobs}

MCP exposes the five tools of a compact gateway by default (six with optional Code Mode). Start with `cy_tools_search({view:"categories"})` to list function counts. Search within a category, for example `{category:"functions",query:"scan"}`, then load `functions.scan` with `cy_tools_describe` and call it through `cy_tools_call`. Every function remains discoverable, including asynchronous jobs and task controls. Names use dotted categories: `desktop.state`, `unreal.workloads`, `jobs.submit.run`, `jobs.get_job`, `tasks.finish_task`. The original CLI names stay valid; `CYSF_MCP_DEFERRED_TOOLS=0` restores the full original MCP catalogue for older clients. External agent CLIs use their native MCP configuration.

Add `grep:{"text":"error","ignore_case":true,"limit":20,"context_lines":1}` to `cy_tools_call` for native result filtering. Continue reading the retained result with `cy_resources_grep`, copying `resource.uri`, the same search settings and `cursor:nextCursor`, until `complete:true`. Never repeat an operation to read another page. Handles expire and belong to their caller.

**Code Mode embarqué** in the Assistant is enabled by default in the standard build. `CYSF_MCP_CODE_MODE=0` or its checkbox disables it. The assistant can then chain `await tools.call(...)` inside `cy_tools_execute` and return selected final fields. JavaScript runs inside the application without Node.js or shell. Permissions and the message's changes setting apply to every tool. Without Code Mode, use separate calls.

The documentation index is enabled by default through `cy_tools_search({view:"documentation"})`; `CYSF_MCP_DOCUMENTATION=0` disables it. Discovery loads metadata only. Read entries marked `readable:true` with `cy_resources_read`; the full English and French manuals are explicitly available as text resources. CyDoc and other reader links require the client's reader. `CYSF_MCP_DOCUMENTATION_INDEX` selects a custom index; links alone do not download documents.

The following legacy sequence requires `CYSF_MCP_DEFERRED_TOOLS=0`. With the default gateway, call the corresponding dotted names through `cy_tools_call` after loading their schemas.

1. Call `op_run` with the project/device inside `parameters`.
2. Poll the returned job with `cy_get_job` until terminal.
3. Call `op_prepare`, generate complete HLSL, then submit `op_propose` with parent/change metadata.
4. Wait again; inspect validation and measurements before the next branch.
5. Export to a persistent directory before `cy_finish_task` removes temporary files.

An optional HTTP model connector for `optimize` uses `CYSF_LLM_URL`, `CYSF_LLM_MODEL` and optionally `CYSF_LLM_API_KEY`. It is separate from MCP. No provider or model is required to run supplied candidates or use the exported shaders.


# Prepare and resume validation campaigns

## Desktop scene suites {#desktop}

A suite lists compiled variant/scene/probe selections. `unreal-scene-suite-create` snapshots experiments and scene bundles. `unreal-scene-suite-run` accepts engine/host and `--max-items`; inspect and export with the matching commands. Backend/adapter are fixed at creation. **Scènes en lot** presents the same workflow. Finished rows are preserved; inspect passed, rejected and inconclusive counts separately.

## Android campaign rows {#android}

| `kind` | Frozen inputs and process roles |
| --- | --- |
| Material scene (default) | One APK, map/material, candidate/probe, camera plan; original/candidate/probe/restored |
| `global_compute` | Original/candidate APK pair for `FCysfRuntimeProbeCS`; seven fixed sizes and 64 guards |
| `buffer_compute` | One APK and UnrealBufferComputePlan; original/candidate/restored |
| `texture_compute` | One APK and UnrealTextureComputePlan; original/candidate/restored |

Declare rows with the correct ABI. Compute rows reject unrelated scene/probe/XR/tolerance options. CLI/CyUI row files may use `scene_plan_file` or `compute_plan_file`, relative to that file. SDK/MCP supplies the resolved inline plan. Creation makes verified snapshots and deduplicates APKs by SHA256; the original input directories may subsequently disappear.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-android-campaign-create ROWS_JSON --destination NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-preview NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-run NEW_CAMPAIGN --max-items 1
& $py app/cysf.py unreal-android-campaign-inspect NEW_CAMPAIGN
& $py app/cysf.py unreal-android-campaign-export NEW_CAMPAIGN NEW_EXPORT
```

## Preview and resume {#resume}

Preview verifies local snapshots and selects the same upcoming rows as the runner. It lists roles, readbacks, APK identities and XR requirements, without ADB, compilation or a new attempt. `inputs_verified: true` is compatible with `device_checked: false`; it is not a headset readiness test or a duration estimate.

`--max-items` limits new rows. Completed `passed`, `rejected_outputs` and `inconclusive` rows stay complete. Technical `error` rows require `--retry-errors`. Cancellation leaves the row pending with a retained attempt; an interrupted row restarts its entire role sequence. Do not credit partial rows as validated. Locks prevent concurrent writers.

## Retained evidence and portable export {#retained}

A row only imports an old validation when you explicitly supply `validation_id` and its complete request matches. Imported evidence has `origin: retained` and its original timestamp; a new device run has `origin: run`. Reusing evidence is not a fresh measurement.

Inspection rechecks identities and underlying readbacks. Export preserves APKs, SQLite backups, raw evidence and checksums. Export before MCP cleanup. A resumed export first verifies and archives its previous checksum receipt; export again after new attempts. Campaign results remain separated by actual hardware and rendering/input configuration. No campaign status promotes correctness-only evidence into performance wins.


# Find your way around the desktop

## Start with a saved project {#project}

Launch `CyShaderForge.exe`. In **Project**, open a `project.cysf.json` or choose an example. Discover GPUs for the selected backend and execution target. Edit the source and test drafts, then use **Save source and tests** before running the reference. Changing a draft alone does not change the saved experiment.

**Run reference** creates the baseline. Use **Variants** to inspect the history, compare sources, choose a parent and export the selected result. The source comparison and validation/measurement panes help explain why an attempt was retained or rejected.

## Choose a panel {#panels}

| Panel | Use it for |
| --- | --- |
| Project / Variants | Source, test settings, reference runs, history and export |
| Agent / MCP | Prepare context and submit complete candidate HLSL |
| Assistant | A tool-capable model connection and chat; enable changes for a message when writes are intended |
| Coverage | Actual compile/execute/validate/benchmark capabilities of the selected GPU |
| Fonctions HLSL / Mémoire | Local function discovery and retained transformation evidence |
| Unreal / Lots Unreal | Native capture, compilation, selected jobs and batches |
| Scènes en lot | Resumable scene validation suites |
| Quest / XR / Campagnes Quest | Cooked Android trials and prepared campaigns |
| Options | Language, theme, text size, configuration, licences and installed updates |

Some task labels retain their French spelling in the current UI. The manual uses the same operation identifiers in both languages.

## Jobs, preferences and help {#jobs}

The shared progress area shows the active job. **Stop** requests cancellation of the owned worker; wait for a terminal state before starting another trial. **Logs** can be copied for diagnosis. A transport response may arrive before an asynchronous job completes.

Save preferences/configuration in **Options**. Choose English or French there. Use **Help** or **F1** to open the local manual at the current panel's topic; the full `Documentation` folder must stay beside the application. The manual's language follows the selected application language when opened.


# Explore, resume and export variants

## Reference and branches {#history}

An experiment snapshots source, dependencies, tests and execution identity. Keep the reference fixed. `prepare` assembles context for a chosen strategy; `candidate` reads a complete candidate file, while `propose` accepts the proposal through the shared operation interface. Use `--parent VARIANT_ID` to explore from an intermediate variant. The history keeps each parent, source change, validation decision and measurements, including unsuccessful attempts.

Choose numerical permissions in the project before running. Precision changes, approximations and thread-group changes must satisfy the declared constraints. A textual token check does not establish mathematical equivalence; the fixtures and specialised validation define the tested scope.

## Resume an existing experiment {#resume}

Open its directory in the desktop or run `inspect EXPERIMENT`. Continue with the same backend, device and retained implementation/compiler context. If identities or immutable files differ, create a new experiment or recapture the host context rather than editing the saved evidence. Cancellation keeps the attempt history; wait for the worker to stop before resuming.

## Export before cleanup {#export}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

The selected source, includes, tests, raw measurements, reports and history accompany the result. `checksums.json` checks package integrity. `integration-result.json` carries the variant/parent, original and proposed identities, source/patch/report paths and host metadata.

A patch is relative to the variant's parent. Applying the last patch directly to the original is incorrect for a multi-step branch. A connector should use the final selected source and the correct base hash, show the diff, preserve a backup and reject conflicts. See [host integration](doc:integration#host).

MCP task workspaces are temporary. Export to a persistent directory **before** `cy_finish_task`. Reopen that export after cleanup; a completed MCP call alone is not a completed GPU job.


# Discover and reuse HLSL functions

## Discover without executing {#discovery}

Discovery runs on the CPU when loading saved projects, preparing context or processing variants; explicit scans also accept HLSL files, directories, project manifests and verified Unreal captures. It finds exact lexical definitions, renamed definitions, similar functions and static callers. Similarity is a discovery aid, not proof of equivalent behaviour.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py functions-scan app/demo/functions/repeated.hlsl
& $py app/cysf.py functions-query --query Evaluate00
```

Results include occurrences, lines, callers and separate dependency/compiler context fingerprints. Scans do not download includes or copy an engine. Limits are 512 files, 32 MiB total and 2 MiB per source; batch larger inventories explicitly. `--function-index-dir` or `CYSF_FUNCTION_INDEX_DIR` chooses the persistent index. The default database size cap is 32 MiB; configure `CYSF_FUNCTION_INDEX_MAX_MIB` explicitly when needed.

## From a function to a reusable replacement {#reuse}

1. Use `functions-plan` to identify a target in a verified capture.
2. Create a fixture with `functions-fixture`, declaring parameter domains and deterministic inputs. Both versions receive the same saved bytes. Textures, opaque resources and derivatives require an explicit compute or pixel fixture.
3. Run the ordinary reference/candidate experiment. Preserve the signature, dependencies and numerical permissions.
4. Use `functions-record` with an explicit `contract.input_domain`. The candidate must be a valid direct child of the original whose only lexical edit is the selected function body. Saved outputs are independently checked again.
5. Query `functions-library`; `functions-apply` writes a new candidate for exact matches. Renamed or near matches require review. Compile and validate it in the target context.

Domains use `min`/`max`, cycling `values` or uint32 `bits` for encoded floats. Define valid divisors and normal/texture encodings. Fixtures allow up to 4096 rows and 2 MiB of source/input data; the retained library is capped at 32 MiB.

## Inspect before measuring {#spirv}

`spirv-inspect` compares raw SPIR-V or supported uncompressed Unreal containers, checking instruction boundaries and payload framing. It supplies byte size, instruction, branch and texture-read counts. It is not a semantic validator or a runtime estimate. Compilation may inline or remove functions; always measure the resulting complete workload. Reuse does not transfer a previous gain score or install an Unreal override.


# Install and update

## Installed Windows copy {#installed}

Run the trusted offline CyInstaller setup, choose an empty destination, then start `CyShaderForge.exe`. The per-user Windows x64 installation includes its Python, CyUI, native workers, MCP bridge and DXC. A suitable GPU driver is still required. Unreal and Android development tools are separate prerequisites for those workflows.

Use **Options → Check for updates** to open CyInstaller. Launching with `--check-updates` opens the same window. The local engine verifies the configured GitHub source over HTTPS and SHA-256 hashes and supports restoring the previous version. This release explicitly uses `signing.mode: github`; it does not carry an Ed25519 release signature. If its engine or receipt is missing, rerun the trusted setup or use the engine's `repair --dir` procedure for an identifiable managed installation.

## Choose an installation directory {#directory}

The per-user default is `%LOCALAPPDATA%\Programs\CyShaderForge`. The final folder, Start menu shortcut and Windows uninstall entry all use **CyShaderForge**. You can choose another empty directory, including another drive, provided your account can write there. Program Files is not required; a protected destination may require additional permissions.

Changing the default does not move an existing installation. Keep updating a managed installation through its own engine at its recorded location. To relocate an installed copy, close it, back up its AppData folders and external projects outside both installation roots, uninstall **without deleting configuration/data**, then run the trusted setup in the desired empty directory. Start the new copy and verify settings and projects before removing the backup. Do not rename an installed program folder or edit receipts/registry paths. Moving an entire [portable copy](doc:installation#portable) follows a separate supported workflow.

A fresh setup refuses a nonempty destination before legacy cleanup actions. If an older installation occupies the normal directory, preserve its data and use its verified uninstaller first; confirm the target is available before running setup. Do not add an installer suffix to work around an occupied folder.

## Build from source {#source}

Requirements: Windows x64, Python 3.11+, Visual Studio 2022 with Desktop development with C++, CMake and a Windows SDK supplying DXC. Build dependencies include CyMCPSDK, CyUI and TLS-capable libcurl; prefer static x64 Schannel libcurl. Supply `-CurlRoot` if needed.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File app/scripts/setup.ps1
.\CyShaderForge.exe
```

Setup prepares a local Python environment, pinned dependencies and checksum-verified SPIR-V DXC, builds the workers and launcher, generates demonstrations, and runs software checks. It does not install a GPU driver. Run setup separately on each machine.

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/build.ps1
& .\runtime\python\Scripts\python.exe app/tool.py sdk-version
```

The build prefers a sibling CyMCPSDK checkout; `-CyMCPSDKRoot` selects another. The pinned fallback is 0.8.0 (`721df76`), including its parallel HTTP timeout fix. CyUI is pinned to 1.3.0. `app/dependencies.lock.json` and `app/requirements.lock.txt` are the version records. Release workers live in `runtime/build/Release/`.

The JavaScript gateway is built and enabled by default. Disable it with `CYSF_MCP_CODE_MODE=0` or the Assistant checkbox; `app/scripts/build.ps1 -CodeMode:$false` excludes the module from a custom build. The documentation index is enabled by default and loads bodies only on explicit reads; `CYSF_MCP_DOCUMENTATION=0` disables its discovery view. `-Insight` compiles optional CyInsight instrumentation; `CYSF_TRACE_FILE` selects the application's capture file. `-QuickJSSource` and `-CyInsightSource` select local dependency sources. Custom builds without Code Mode keep the ordinary gateway available with `CYSF_MCP_CODE_MODE=0`. `sdk-version` reports the binary's capabilities.

## Files and recovery {#data}

| Kind | Installed copy | Source checkout |
| --- | --- | --- |
| Preferences | `%APPDATA%\CyberAlien\CyShaderForge` | `data/settings` |
| Jobs, index, examples, exports, logs | `%LOCALAPPDATA%\CyberAlien\CyShaderForge` | `data` |
| Unsaved closing drafts | `recovery` under the data directory | `recovery` under `data` |

Projects opened elsewhere stay in place. To migrate, close both copies, keep an external backup and install into a new empty directory. Compare conflicting settings/data before copying them. Reopen personal projects at their original locations.

The installed CLI uses `runtime/python/python.exe app/cysf.py`; the checkout CLI uses `runtime/python/Scripts/python.exe app/cysf.py`. For compiler or worker overrides, see [backend setup](doc:pipelines#vulkan).

## Autonomous portable copy {#portable}

[Download the complete Windows x64 portable archive](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-portable.zip), extract everything and start `CyShaderForge.exe`. Keep `_cyinstall/`, the private Python runtime and the complete manual together. The smaller `*-portable-payload.zip` is an updater input, not the user archive.

Settings live in `data/settings`; projects, examples, jobs, exports, cache and logs stay under this copy's `data/`. CyInstaller preserves the entire `data/` directory through updates and rollback. Close the application before moving its whole folder. A moved copy resolves its receipt and data relative to its new root; it does not update an installed copy or another portable directory.

Use **Options → Check for updates** or `CyInstallerUpdate.exe` in this portable folder. Updates prepare files before asking for normal closure; unsaved drafts are checkpointed under `data/recovery`. The local engine relaunches the app with `--cy-updated-from`; startup confirmation remains enabled. Rollback retains the previous program version while keeping user data.

## GitHub access and migration {#trust-migration}

The release repository is private. Manual downloads require your GitHub access; the runtime engine's unauthenticated online checks/downloads cannot retrieve private assets. No account token is included. Online updates become available when the configured release assets are accessible without authentication. Offline setup and portable extraction remain available to authorised users. Windows x64 is the application distribution; the Android runner does not constitute a Linux application build.

No earlier CyShaderForge release was published in this repository at this transition. Local 0.19.0 setups used Ed25519. If you installed one, an ordinary update to GitHub mode is deliberately refused. Close the old application, back up its AppData configuration/data and external projects, uninstall it **without a clean/data purge**, then install the current version in a new empty directory. The permanent app ID and installed AppData paths remain unchanged. Restore a backup only after comparing existing files. Do not edit receipts, erase trusted keys or bypass signature checks to force an in-place downgrade. Keep the original setup for recovery until the new installation has been confirmed.


# Integrate a host application

## Core boundary {#architecture}

CyShaderForge's Python core owns project validation, experiment history, worker lifetime and transformation memory. Isolated D3D12/Vulkan workers compile/execute declared workloads. CyUI, CLI and CyMCPSDK use shared application handlers. Engine types such as `FString`, `FShader`, UObject and RHI objects stay outside the core.

Explore the graph to follow each responsibility. Its text view lists the same nodes and connections; links open the related manual pages.

```graph
{"id":"integration-flow","nodes":[{"id":"host","title":"Host connector","description":"Exports source, resources and host identity; reviews durable changes.","x":0,"y":0,"outputs":[{"id":"bundle","label":"Portable bundle","type":"exec"}],"link":"doc:integration#host"},{"id":"core","title":"Experiment core","description":"Checks projects and keeps immutable history and evidence.","x":340,"y":0,"inputs":[{"id":"bundle","label":"Input","type":"exec"}],"outputs":[{"id":"trial","label":"Trial","type":"exec"},{"id":"export","label":"Selected result","type":"exec"}],"link":"doc:experiments#history"},{"id":"gpu","title":"Isolated GPU worker","description":"Compiles, compares observable outputs and measures the declared interval.","x":680,"y":0,"inputs":[{"id":"trial","label":"Request","type":"exec"}],"link":"doc:results#timing"},{"id":"review","title":"Host review","description":"Checks the real host workload before applying a source change.","x":680,"y":260,"inputs":[{"id":"export","label":"Result","type":"exec"}],"link":"doc:unreal-scenes#validation"}],"links":[{"from":["host","bundle"],"to":["core","bundle"]},{"from":["core","trial"],"to":["gpu","trial"]},{"from":["core","export"],"to":["review","export"]}]}
```

## Incoming and outgoing contracts {#host}

A connector produces a valid v1/v2 project directory and consumes an export. `HostConnector` describes export-context, preview-change, apply-reviewed-change and validate-in-host responsibilities. Materialise virtual includes as portable relative files and preserve their host mapping and original SHA256. Keep compiler definitions, resources, bindings and state explicit. Opaque `integration.targetPlatform` metadata does not activate remote execution.

The integration receipt remains v1. Before applying a result, verify original host hashes, show the diff and retain a backup/transaction. Divergent sources are a conflict. Use the final variant and correct patch base for a branched history. A compiled in-memory swap is not durable application. [Unreal cook](doc:unreal-cook) implements a separate audited source override path.

## Cooperate with a profiler {#profiler}

CyGPUInspector can supply observed dispatches, resources and timing context through its own MCP server. A decompiled shader is a reconstruction and should retain that provenance. Build explicit fixtures, run the CyShaderForge experiment, then measure again in the host scene with representative conditions. Capture data is not a general replay mechanism. Per-command, pass, isolated-kernel and frame intervals cannot be treated as the same metric. No CyGPUInspector component is incorporated into CyShaderForge.


# Use transformation memory

## Recipes and observations {#recipes}

The local memory stores reusable recipes and the evidence of their applications. Candidate/proposal operations record outcomes automatically. An explicit `transformation` supplies an immutable key, title, strategy, recipe, preconditions and scope. Without it, an `observed-*` entry retains the supplied description or exact patch; the application does not infer that two edits are the same recipe.

Reuse a key only for exactly the same definition. A new approximation, precondition or operation needs a new key. Strategy names include `loop_unroll`, `texture_fetch_reduction`, `branch_restructuring`, `uniform_specialization`, `precision_reduction`, `math_approximation` and `manual`. Precision reduction requires permission; approximation requires a nonzero tolerance. Preconditions still require review.

## Recover and inspect evidence {#evidence}

`memory_record` can import an existing non-original variant, including retained timeout/cancellation results, if its immutable source, inputs and artifacts still match. It does not repeat a GPU trial. If memory recording failed after a trial, the experiment history remains available for retry.

The memory keeps source/artifact identities, configurations and outcomes. A correctness-only host result stays distinct from a stable measured win. Different GPU/driver/backend/scene configurations are not merged into a universal score. `prepare` and `unreal_prepare` provide bounded relevant hints to agents.

## Storage and export {#storage}

In a checkout the default directory is `data/transformation-memory`; installed copies use their user data directory. Override it with `CYSF_MEMORY_DIR`, `--memory-dir`, or the SDK's `memory_dir`. It is outside temporary MCP workspaces. `memory.json` and referenced evidence are authoritative; `memory.index.sqlite3` is a derived, rebuildable index. Concurrent writers can return `Busy`; retry after the other writer finishes.

Use the memory operations exposed by `list-operations` and `describe-operation` to query and export a dataset. No trained model is bundled, and this memory does not train a model or upload data on its own.


# Understand CyShaderForge

CyShaderForge helps shader developers test AI-assisted HLSL transformations on real GPUs. Start with a shader and its resources, define expected outputs and constraints, compare candidates, and export a chosen result. The exported shader needs no AI model.

## Choose a starting point {#getting-started}

| Your goal | Start with |
| --- | --- |
| Try a complete, small example | [First experiment](doc:quickstart) |
| Install or build the Windows app | [Installation](doc:installation) |
| Work in the desktop interface | [Find your way around](doc:desktop) |
| Test a shader from Unreal | [Unreal workflow](doc:unreal) |
| Execute on Meta Quest | [Standalone Android runner](doc:quest) or [Unreal Android](doc:unreal-android) |
| Diagnose an unexpected result | [Troubleshooting](doc:troubleshooting) |

## What an experiment proves {#scope}

Compilation, execution, correct output and a measured improvement are separate outcomes. Passing the declared cases establishes correctness for those cases. Timing belongs to the recorded GPU, driver, compiler, backend and conditions. A faster isolated shader still needs representative validation in its host application.

```diagram
{"type":"flow","title":"From source to a reusable result","description":"Only candidates with acceptable outputs proceed to performance comparison. The host application remains a separate validation step.","nodes":[{"id":"project","label":"Source, resources, test cases","x":0,"y":0},{"id":"validate","label":"Compile and compare outputs","x":260,"y":0},{"id":"measure","label":"Measure eligible candidates","x":520,"y":0},{"id":"export","label":"Export and validate in the host","x":780,"y":0}],"edges":[{"from":"project","to":"validate"},{"from":"validate","to":"measure"},{"from":"measure","to":"export"}]}
```

## The objects you will use {#concepts}

- **Project:** source, includes, resources, fixtures, numerical rules and benchmark policy in `project.cysf.json`.
- **Experiment:** an immutable reference snapshot plus a branchable history of candidate attempts and their evidence.
- **Variant:** one proposed transformation, linked to its parent. A rejected variant remains useful history.
- **Export:** a portable selected result, reports and resumable experiment. Export before an MCP task's temporary workspace is cleaned up.
- **Host validation:** an Unreal or other application scenario checking the resources and passes that actually use the shader.

Windows x64 is the desktop target. D3D12 and Vulkan have distinct device lists and capability checks. The Android ARM64 runner uses Vulkan over ADB. Consult [supported pipelines](doc:pipelines#support) before preparing a workload.

## Read the manual {#navigation}

Use the topic tree for reference and the previous/next links for a learning path. Search with **Ctrl+K**; results can open the relevant section directly. Switch between English and French without changing the topic. **My space** holds bookmarks and personal notes; their persistence depends on browser storage. Diagrams enlarge inside the reader and close with Escape. Graphs scroll with the page until you choose **Explore graph**.


# Choose a backend and pipeline

## Support is a set of separate capabilities {#support}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices --backend vulkan
& $py app/cysf.py capabilities --backend vulkan --adapter 0
```

| Workload | Execution contract |
| --- | --- |
| Compute | Declared buffers/textures/constants and dispatch |
| Vertex/pixel, geometry, hull/domain | Offscreen linked raster pipeline and declared state |
| Mesh/amplification | Mesh + pixel, optional amplification, direct groups on capable GPUs |
| Inline RayQuery | Compute fixture, native acceleration structures and supported features |
| Dedicated ray tracing | DXR/Vulkan pipeline, shader tables, triangles or procedural AABB |
| Unreal shader | Native capture/compile plus a separate representative workload or scene |

The device's features and formats decide what can run. No software GPU is silently substituted. MSAA depth/stencil readback, `SV_StencilRef`, mixed compute/raster sequences, bindless/nonuniform indexing and dynamic ray scenes remain outside the documented general contract.

## D3D12 and Vulkan setup {#vulkan}

D3D12 uses DXC from PATH or the Windows SDK; `CYSF_DXC` and `CYSF_WORKER` select explicit paths. Vulkan uses the system loader plus the SPIR-V compiler; `CYSF_DXC_SPIRV` and `CYSF_VULKAN_WORKER` override them. Compare variants within the same backend and context.

Register spaces are explicit. In v1 Vulkan set 0 maps `tN` to N, `uN` to 32+N and `b0` to 64. For v2 use the project's declared spaces and the schema's binding contract. Reflection checks layouts before execution. Host transfer time and Vulkan render-pass scope remain identified separately in results.

## Arrays and multipass compute {#advanced}

Fixed descriptor arrays require every element's fixture and consistent ABI. `descriptor_array` uses a declared `size` and per-resource `index` (2–32 elements). It does not enable unbounded bindless resources.

`pipeline.type: compute_sequence` declares 2–16 ordered passes sharing GPU allocations. `selected_pass` identifies the only mutable source. Other pass sources remain immutable. UAV resets occur before the whole chain, not between passes. Conservative barriers keep writes visible. Compare the total paired time; per-pass metrics explain behaviour but do not replace the chain total.

## Ray tracing {#ray-tracing}

Inline RayQuery and dedicated pipelines are separate contracts. Dedicated stages include raygeneration, miss, closesthit, anyhit, callable and intersection. Extended scenes support uint16/uint32 indexed triangles, named shader libraries, multiple records and local uint32 record constants. Check index bounds, unique entries and table references before running. These are static replay scenes with explicit resources; a cooked game shader still needs its host context.

Quest 3/Adreno 740 has exercised compute, named offscreen raster cases and inline RayQuery. Its qualified driver does not expose mesh/amplification or dedicated ray pipelines. See [Android setup](doc:quest).


# Describe a portable shader project

A bundle is a directory containing UTF-8 `project.cysf.json` and its source/data files. Paths are relative to that file. Start with a complete generated demo and edit a copy; a shader alone does not supply the data and pipeline state required to execute it.

## Fields shared by projects {#fields}

| Field | What to provide |
| --- | --- |
| `schemaVersion`, `name`, `backend` | Supported version, readable name, `d3d12` or `vulkan` |
| `source` | Main file, exhaustive includes, entry point, profile, allowed compiler options and definitions |
| `resources` | Names, types, SRV/UAV/CBV bindings, spaces and layouts |
| `tests` | Named input cases, initial resource values, constants, dispatch/draw domains and optional independent outputs |
| `comparison` | Absolute/relative tolerances and nonfinite policy |
| `constraints` | Numerical permissions, allowed group changes and transformation restrictions |
| `benchmark` | Selected cases, warmups, repetitions, pairing and stability/acceptance policy |
| `integration` | Opaque producer/host metadata; this block does not execute commands |

## Existing compute projects: v1 {#v1}

Version 1 remains accepted. It describes up to 16 scalar structured buffers of four-byte `uint32`, `int32` or `float32`, in register space 0. At least one observable UAV is required. Constants occupy up to 32 DWORDs at `b0, space0`; supply HLSL padding, for example `[Count, 0, 0, 0]`. Encode floating-point constants as uint32 IEEE754 bits.

Each resource needs exactly one fixture source: a file, inline `values` or a fill/random `generator`. Files have exactly the declared byte length. Independent `expected` files, when provided, must cover every UAV. `groups` declares fixed group counts; `elements` derives groups from reflected `numthreads`. Do not specify both. Without either, the domain is `[count,1,1]`.

## Extended resources and graphics: v2 {#v2}

Use v2 for structured/vector/raw/typed buffers, textures and samplers, explicit constant buffers and graphics pipelines. Structured fields need explicit offsets and stride; padding is not compared as a shader value. Reading mip chains and writing a selected mip are distinct views. Declare formats and complete fixtures matching the selected view.

Raster projects describe linked stages, vertex/index buffers, topology, instances and draw counts. State includes one to eight colour targets, clear/blend/write masks, depth/stencil and supported MSAA. Only the selected source changes; linked stages and resources remain part of the immutable context. See [pipelines](doc:pipelines) for descriptor arrays, sequences and ray tracing.

## Check before execution {#checks}

Literal relative includes must be declared, resource names and bindings must be unique, and reflection must agree with layout and group declarations. Device capabilities can impose tighter limits than the schema. Keep edge cases such as partial workgroups and boundary sizes. Set tolerances from the numerical contract, not merely to make a failed candidate pass.


# Run a standalone shader on Quest

The standalone runner executes compute, offscreen raster and supported inline RayQuery under the Android shell. It shares projects, validation, memory and exports with desktop experiments. It does not replace shaders in another installed game. Cooked Unreal APK trials use a [separate harness](doc:unreal-android).

## Prepare the worker {#build}

Run the Windows setup first. Install Android platform-tools, an NDK, Ninja and CMake 3.24+. Build with `powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1`. SDK discovery uses `ANDROID_HOME`, `ANDROID_SDK_ROOT`, then the Windows local SDK directory. The script does not install SDK packages.

The output is `runtime/android-arm64/cysf-vulkan-worker`, ARM64/API 29+, with a build receipt. `CYSF_ANDROID_WORKER` and `CYSF_ADB` select explicit worker/ADB paths. A neighbouring build receipt must match the selected worker hash.

## Authorise and connect {#connect}

Enable developer mode and USB debugging, connect the headset and accept debugging authorisation inside it. Check `adb devices`. Automatic selection requires exactly one authorised device; otherwise pass `--android-device SELECTOR`.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py devices --backend vulkan --execution-target android
& $py app/cysf.py capabilities --backend vulkan --execution-target android
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

**Expected result:** the Android GPU identity appears, the reference/correct/incorrect cases are evaluated on the device, and a resumable export is produced. An ADB time is not a GPU time.

## Keep the execution target {#run}

Use `app/demo/project.vulkan.cysf.json` with `run`, and keep `--execution-target android` on run/candidate/compile/optimise operations. The project chooses Vulkan; the operation chooses Android. There is no desktop fallback. Saved Android experiments require the same device/firmware/compiler/worker identities to continue.

Reports separate GPU timestamps from upload/process/download wall times and retain Android/SoC/driver/compiler identity. Battery/thermal readings may be unavailable; battery temperature is not GPU temperature. Clocks, power and XR load are not controlled. Repeat under representative conditions before interpreting a gain.

Cancellation stops the owned bridge and attempts cleanup of its unique run directory. Device disconnection can prevent immediate cleanup; the device-side deadline bounds a live trial when available. Other applications are not stopped. For errors, use [ADB troubleshooting](doc:troubleshooting#adb).


# Run your first experiment

**Goal:** use the supplied integer stencil to see a complete experiment without an AI provider. You need a prepared [Windows checkout](doc:installation#source) and a compatible GPU. Run commands from the repository root. For an installed copy, use `runtime/python/python.exe` in place of `runtime/python/Scripts/python.exe`; developer demo scripts require the source checkout.

## Choose the device {#device}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
& $py app/cysf.py capabilities --backend d3d12 --adapter 0
```

Choose an index from the list for the backend you will actually use. For Vulkan, add `--backend vulkan` to device discovery and use the Vulkan project below.

**Expected result:** the report names your physical GPU and separates compile, execute, validate and benchmark capabilities. If discovery fails, start with [device diagnosis](doc:troubleshooting#device).

## Run the complete demonstration {#demo}

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend d3d12 -Adapter 0
# Alternative, in a separate experiment:
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend vulkan -Adapter 0
```

The script uses a new output directory. It checks the original against independent CPU expected outputs, evaluates the loop-unrolled candidate, rejects an intentionally wrong candidate, and exports the correct one. The nine correctness cases include partial thread groups, zero inputs, overflow and fixed random data.

**Expected result:** a reference passes, the correct candidate is retained and the incorrect candidate is rejected. The correct candidate may be slower; correctness does not promise speedup. Inspect the paths printed by the command.

## Repeat the steps yourself {#steps}

```steps
{"items":[{"title":"Create the reference","body":"Run the first command below and copy the returned experiment path. Use that path wherever `EXPERIMENT` appears.","result":"The original has saved source, input snapshots and validation results.","troubleshooting":"If the reference fails its oracle, resolve the input, resource or shader error before proposing a candidate."},{"title":"Prepare and compare","body":"Prepare context, then submit the two supplied candidates. Keep the returned IDs so you can identify the correct one.","result":"Both attempts appear in the same experiment with distinct decisions.","troubleshooting":"A rejected candidate is an expected demonstration result. Read its differences rather than treating it as a transport failure."},{"title":"Export the chosen result","body":"Inspect, select the correct variant ID and export to a new persistent directory.","result":"The export contains the shader, report, checksums and resumable experiment.","troubleshooting":"Choose an unused destination and export before cleaning up an MCP task."}]}
```

```powershell
& $py app/cysf.py run app/demo/project.cysf.json --adapter 0 --conditions 'Idle machine; clocks not locked'
& $py app/cysf.py prepare EXPERIMENT --strategy loop_unroll
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/unrolled.hlsl --adapter 0
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/incorrect.hlsl --adapter 0
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

For Vulkan, start with `app/demo/project.vulkan.cysf.json`. `EXPERIMENT`, `VARIANT_ID` and `NEW_EXPORT_DIRECTORY` are values from your run, not literal example files. Read [results](doc:results) before deciding which transformation to keep.


# Interpret validation and timings

## Read the decision first {#decisions}

| Observation | Meaning | Next action |
| --- | --- | --- |
| Compilation succeeded | The compiler accepted this context | Check execution and outputs |
| Output mismatch | Declared observable values differ | Inspect indices and maximum errors; correct the candidate |
| Correct, slower candidate | Valid on the cases, no speedup | Retain as an intermediate if useful |
| Unstable/non-comparable timing | Evidence cannot support a numerical gain | Check conditions and timestamp resolution, then repeat |
| Scene `passed` | Declared host cases passed | Keep the exact scene/resource/hardware scope |
| Scene `inconclusive` | Reference unstable or probe not visible, for example | Fix the scenario before judging the candidate |
| Campaign `finished` | Every row has a terminal decision | Read passed/rejected/inconclusive counts separately |

## Numerical comparisons {#numeric}

Integer outputs are exact. Floating-point comparisons use:

```text
abs(actual - reference) <= absolute_tolerance + relative_tolerance * abs(reference)
```

The project also declares nonfinite handling. `reject` rejects NaN/Inf pairs; `same` accepts two NaNs or infinities with the same sign. Inspect the differing count, maximum errors and first failing indices. If independent expected outputs exist, the original must pass them too. Passing the original alone is insufficient when the original is wrong.

## Understand the measured interval {#timing}

Standalone benchmarks retain GPU timestamps, warmups, repeated raw samples, medians, dispersion and paired original/candidate order. Compilation, initialisation and transfers are separate. Transfers use host wall time, not GPU time. Outputs are reset between trials. Multipass totals include the chain's barriers; per-pass intervals should not be summed to reconstruct the total.

The stencil policy uses four alternating pairs at two sizes, 10 warmups and 31 samples per measured run. Read the saved project's policy for other workloads. Zero or unresolved intervals produce a non-comparable result and `null` gains; `null` is not 0%.

## Keep the scope attached {#scope}

Desktop D3D12/Vulkan paths have been exercised on NVIDIA and AMD integrated graphics. UE 5.5–5.8 plugin capture/compilation results do not establish the same scene/cook coverage on every version. Named UE 5.5.4 scenes and Quest 3/Adreno 740 cases are narrower proofs. Other GPUs, firmware, permutations, scenes and host versions require their own tests.

Static SPIR-V metrics describe instructions and binary structure; they do not estimate runtime. Identical binaries do not substantiate an optimisation. Cooked Android scene validation keeps `benchmarked: false` and no performance gain. XR frame samples, SceneCapture intervals and isolated dispatch timings have different scopes. Use representative host trials before making game-level claims.


# Resolve an unexpected result

## GPU or backend is unavailable {#device}

**Check:** run `devices` and `capabilities` for the same backend, adapter and execution target as the trial. D3D12 and Vulkan indices can differ. Verify the driver, DXC path, selected worker and required shader features.

**Remedy:** choose the physical device's returned index and a supported fixture. For Vulkan check the SPIR-V compiler and system loader. A missing feature cannot be corrected by selecting compile-only success.

**Success:** capabilities identify the intended device and enable the needed execution path. See [backend setup](doc:pipelines#vulkan).

## Compilation or project loading fails {#compile}

**Check:** read the exact compiler/schema/reflection error. Verify includes, relative paths, entry/profile, definitions, bindings, stride and constant padding. Unreal additionally requires the captured engine/compiler-build identity.

**Remedy:** fix the authored project or candidate and rerun. Recapture after engine/plugin identity changes. Create a new experiment after incompatible implementation changes.

**Success:** the project and artifact pass preflight without altering old evidence. Continue to output validation.

## Outputs differ, or the reference fails {#outputs}

**Check:** inspect first differing indices, maximum error, fixtures, independent expected files, dispatch and reset state. Integer results must match exactly.

**Remedy:** fix data/layout/shader logic. If the original fails its oracle, correct the reference experiment first. Increase a floating-point tolerance only when the numerical requirements justify it.

**Success:** reference and intended candidate pass all declared cases; the deliberately wrong control still fails.

## No gain or unstable timings {#timing}

**Check:** read raw samples, dispersion, paired order, timestamp resolution, clocks/load and exact measured interval. A tiny interval may be non-comparable. Check whether candidate and original binaries differ.

**Remedy:** use representative larger workloads, stable conditions and a new run when appropriate. Retain a correct slower intermediate if useful.

**Success:** a stable comparable series supports the reported decision. Never convert unknown gains to 0% or a wall time to GPU time.

## Scene validation is inconclusive {#scene}

**Check:** repeated/restored references, visible probe, camera framing, selected resident shader, asset/configuration identities and declared time inputs.

**Remedy:** correct the plan/probe and recapture changed dependencies. For UI use its SImage profile; for mobile HDR/temporal trials require native acknowledgements.

**Success:** stable references and a visible probe make the candidate decision meaningful. A terminal campaign alone is insufficient.

## Quest is missing or a trial times out {#adb}

**Check:** `adb devices`, headset debugging authorisation, multiple devices, ARM64 worker hash and SDK paths. XR requires headset presence and active focus. Read transfer and worker logs separately.

**Remedy:** authorise the device, supply its selector, rebuild a mismatched worker/APK, or allow a justified longer worker timeout for transfers/cold startup. Keep the failed attempt; retry campaign errors explicitly.

**Success:** the requested physical device acknowledges the exact worker, APK and input plan. A local preview with `device_checked: false` does not confirm this.

## MCP returned but the result is missing {#mcp}

**Check:** poll `cy_get_job`; inspect terminal state and the saved experiment. Check whether task cleanup removed a temporary directory.

**Remedy:** wait for completion, export to a persistent path before `cy_finish_task`, and reopen the export. Resolve `Busy` after the other writer finishes.

**Success:** retained files, checksums and history can be inspected after session cleanup.

## Help opens blank or loses personal notes {#reader}

**Check:** keep `Documentation.html`, `DocAI.md` and all of `DocData` together. Open the HTML, not `manifest.json`. Check that the fragment names a real page/anchor. Browser file-origin policies can restrict personal storage.

**Remedy:** restore the entire exported folder, clear search filters if a topic is hidden, and choose the intended language. Use a browser permitting local scripts/storage for notes. The manual requires no web server or network connection.

**Success:** topic tree, search, English/French switching, diagrams and graph text view work from the local HTML. Notes persist only if the browser allows storage for that location.


# Validate cooked Unreal shaders on Android

## Prepare a qualification APK {#apk}

Use the supplied private Unreal Android/OpenXR harness with the matching engine and Android build tools. `unreal_android_package`, `unreal_android_run`, `unreal_android_validate` and `unreal_android_scene_validate` are exposed through CLI/SDK/MCP and **Quest / XR**. Discover exact arguments with `describe-operation`. These development APKs are qualification workloads, not general replacements for installed games.

Native compile identities, source/artifact hashes, APK identity, Android GPU/driver/firmware and raw outputs accompany each assessment. A target-format compilation on Windows is separate from running it on the device. OpenXR trials require an actual active stereo session and VR focus; merely requesting XR is insufficient.

## Cooked Material scene trials {#material}

Select a compiled mobile vertex/pixel candidate, a distinct compiled probe, an APK, map and exact Material object path. With the optional runtime cooked-library hook, the **same APK** runs original, candidate, visible probe and restored original processes. Reference images repeat. The receipt links the requested native shader to the resident identity; these are Unreal identity conventions, not an independent GPU bytecode attestation.

Stable references and visible probes are required. `passed`, `rejected_outputs`, `inconclusive` and technical `error` attempts remain in `android_scene_validations`. The result stays `benchmarked: false`, grants no measured gain and gives no production cook authorisation.

## Camera and rendering plans {#scene-plan}

`scene_plan` follows AndroidScenePlan v1: 1–16 named cases with explicit position, rotation, FOV and extent. CLI loads it with `--scene-plan`; SDK/MCP supplies the object. The transferred plan hash and native acknowledgement are checked. An older APK that ignores it cannot validate the scenario. Different APK/map/material/plan/hardware configurations remain separate in memory.

## Mobile HDR and post-processing {#hdr}

Declare `mobile_hdr`, `post_processing` and `tone_mapper` together in `scene_plan.rendering`. HDR is a cook requirement; other fields select SceneCapture flags. Post-process captures require an explicit HDR plan before starting the worker.

`backbuffer_dither_bits` ranges from 0 to 32. Zero lets Unreal select amplitude from the format; positive values request `1 / (2^bits - 1)`. It changes amplitude, not BGRA8 format. The receipt retains actual rendering configuration, persistent view state and capture flags. Profiles with tonemapper off, on with explicit amplitude, and automatic dither are separate evidence.

## Declared temporal indices {#temporal}

A case can declare `temporal_frame_index` in [0,65535]. The native receipt must acknowledge `temporal_replay` with the requested frame/output indices and `view_setups: 10`. An untimed full-plan warmup precedes references. This controls the two public view sequence indices for the owned capture; it does not freeze world simulation or independently read uniforms from the GPU. Named Quest trials cover indices 0 and 3 in four views, not all temporal/XR behaviour.

## Declared compute buffers {#buffers}

`CyShaderForge.UnrealBufferComputePlan` v1 specifies 1–16 literal uint32 input/scalar cases for `FCysfBufferProbeCS`. `unreal_android_buffer_validate` runs original/candidate/restored in one hook-enabled APK and checks exact outputs and 64 guards. Both references must pass; a failing reference is inconclusive. History uses `android_buffer_validations`.

## Declared compute textures {#textures}

`CyShaderForge.UnrealTextureComputePlan` v1 specifies complete literal R32_UINT Texture2D mip chains, dimensions, selected mip and scalar cases for `FCysfTextureProbeCS`. `unreal_android_texture_validate` uses fixed 8×8 groups and guarded uint32 outputs, including partial groups. It retains `android_texture_validations`, its own oracle and configuration identity. A buffer plan cannot be substituted for a texture plan.

Both declared compute adapters preserve the exact input plan, compiled/native identities and raw buffers. Passing validates only those cases; neither adds arbitrary resource ABI support nor a benchmark. Use [campaigns](doc:campaigns#android) to prepare and resume mixed rows without recompiling.


# Apply a validated source override

## Source engine requirement {#source-engine}

Installed engines can capture, compile and run supported editor validation. Automatic interception and cook substitution require the supplied RenderCore extension **compiled into a private source engine**. The plugin refuses installation when that extension is absent. Installing the plugin cannot activate hooks missing from the engine binary.

Generate the patch with `integrations/unreal/generate_engine_patch.py`, review/apply it in the private engine copy, then rebuild the editor, ShaderCompileWorker and host with the same revision. The generator checks 5.5–5.8 source anchors and does not modify an installed engine. Build.version and RenderCore identities bind captures and overrides; recapture/revalidate after changing the build.

On UE 5.5, `r.ShaderCompiler.JobCache=1` is required so preprocessing reaches the hook. The plugin refuses dependent operations when preprocessing is unavailable. UE 5.6–5.8 preprocess before worker submission and do not require this cache guard.

## Stage, install and roll back {#overrides}

1. Capture the exact cook job and compile the candidate in that context.
2. Validate the selected variant through its representative host workload. Keep the validation ID and probe evidence where required.
3. Use `unreal-stage EXPERIMENT VARIANT NEW_PACKAGE --validation-id VALIDATION_ID` to prepare a reviewable package.
4. Review the final source and identities. `unreal-override-install PACKAGE --engine ENGINE --host-project UPROJECT` installs a persistent project override with a transaction receipt.
5. `unreal-override-rollback --host-project UPROJECT --transaction TRANSACTION_ID` restores the transaction's previous state.

An override is indexed by exact source/context/permutation, not a general text replacement. Runtime resident-binary substitution is a different mechanism and does not install a durable source change.

## Audit the cook {#cook}

Use `unreal-cook MAP --engine ENGINE --host-project UPROJECT --capture-filter FILTER --destination NEW_DIRECTORY`. A precise filter bounds captures but does not narrow the requested cook. Android uses `--target-platform Android_ASTC` and the project's mobile configuration.

Retain cook logs, captures, audit events and output hashes. Check that the intended context was actually applied. Missing counters remain unknown (`null`), distinct from zero. A timeout keeps logs and a timeout record, not a successful cook receipt. `validation_only` changes remain validation-only even when a cook can exercise them.

The named UE 5.5 source Global compute roundtrip includes an audited recook and the selected shader in a packaged game on NVIDIA/AMD. The Mesh Material BasePass pixel path includes scene checks and audited recook; this does not supply packaged-game scene proof for arbitrary materials. Validate the final host workload independently.


# Choose a Material validation profile

## Controlled profiles {#profiles}

The controlled raster/Material adapters run selected compiled artifacts with declared resources and independent expected values. They are useful for a bounded numerical experiment. They do not reproduce arbitrary Mesh Materials, lighting or scene state. Use the native [scene workflow](doc:unreal-scenes) for representative contribution to an image.

## Scalar and vector inputs {#parameters}

`material_parameters_fixture` captures the controlled linear emissive Material with multiple named scalar/vector input cases. Provide `--material-inputs-file` when customising its public input contract. Keep the exact source/context, dependencies and numerical rules with each trial; changing the input plan changes the scope.

## Texture2D and mip selection {#textures}

| Profile | Declared behaviour |
| --- | --- |
| Point | Linear half Texture2D, point filter, mip 0, wrap/clamp |
| Bilinear | UV grid and explicit integer mip |
| Trilinear | UV grid and explicit fractional LOD |

Choose `material_texture_fixture`, `material_mips_fixture` or `material_trilinear_fixture` in `unreal-capture`, with `--material-texture-inputs-file` when needed. The profiles keep separate identities. Native resource bytes, sampler, format and dimensions are checked; independent readback verification applies the captured profile's oracle. An explicit LOD result does not qualify implicit derivatives or arbitrary scene textures.

## Texture arrays {#arrays}

`material_array_fixture` uses `controlled_material_array_v1`: linear RGBA16F `UTexture2DArray`, point sampling, mip 0 and an explicit integer layer. Cases vary array, layer, UV and gain. `layer` must be in bounds. The built-in suite has eight input cases at five extents. Other filters/mips and fractional layers require a different contract.

## Differential generated Material evaluation {#differential}

`app/scripts/prepare_unreal_material_replay.py` converts one verified native pixel capture into a portable v2 project. It keeps `CalcPixelMaterialInputs` and helpers and gives original/candidate identical stored inputs. Inspect SPIR-V layout before execution, then use the ordinary run/propose/inspect/export operations on the desired GPU target.

This adapter targets non-Substrate UE 5.5 layout. It compares generated Material attributes, not the entire native base pass, lighting, skinning, scene textures, MSAA or multiview. Successful differential tests still need native compilation, ABI checks and host validation before a durable override.


# Validate a shader in an Unreal scene

## Prepare representative inputs {#prepare}

Save the map and its assets. Capture a scene bundle using an explicit plan: map, material or shader selection, cameras, resolution and rendering settings. The bundle retains recursive dependencies, configuration, native module identities and resident shader identity. Changes require a fresh capture. Use a separate private project copy for existing-project trials.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py unreal-scene-capture SCENE_PLAN_JSON --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0 --destination NEW_SCENE
& $py app/cysf.py unreal-scene-validate EXPERIMENT --variant CANDIDATE_ID --probe-variant PROBE_ID --scene NEW_SCENE --engine ENGINE --host-project UPROJECT --backend d3d12 --adapter 0
```

Replace capitals with actual paths/IDs from the native capture and compiled experiment. **Expected result:** retained per-view images, trial requests, native identities and an independently checked assessment.

## Why a probe is required {#validation}

The replay compares repeated originals, the candidate, a distinct visible coverage probe and the restored original. A matching candidate is meaningful only if the reference is stable and the probe demonstrates that the selected shader affects the declared views.

```diagram
{"type":"flow","title":"A scene decision","description":"Check reference stability and shader contribution before judging candidate images.","nodes":[{"id":"original","label":"Repeat original","x":0,"y":0},{"id":"candidate","label":"Render candidate","x":230,"y":0},{"id":"probe","label":"Show distinct probe","x":460,"y":0},{"id":"restore","label":"Restore original","x":690,"y":0}],"edges":[{"from":"original","to":"candidate"},{"from":"candidate","to":"probe"},{"from":"probe","to":"restore"}]}
```

An unstable reference or invisible probe is `inconclusive`. A stable, exercised candidate with wrong outputs is `rejected_outputs`. `passed` covers only the declared cases and exact context; it does not prove a game performance gain or grant cook authorisation.

## Extend the workload carefully {#providers}

Named UE 5.5.4/D3D12 trials cover Global vertex/pixel, Mesh Material vertex/pixel, lit materials and post-processing on the qualified GPUs. Additional vertex factories, Niagara, OCIO, Compute Framework and specialised shader maps need replay providers with representative resources and passes. The shared compiler hook captures context broadly, but each execution path needs its own scenario.

For repeated explicit rows, use [resumable scene suites](doc:campaigns#desktop). For UI-domain materials, use [Slate validation](doc:unreal-ui) rather than a world-camera plan.


# Test UI materials in a private project

## Prepare a copy {#project}

Use a saved project and its matching engine. The preparation script copies inputs, preserves configuration bytes and records hashes. It adds the connector and, for blueprint-only projects, a small host module. Existing destinations and external plugin search directories are rejected; vendor needed plugins into a private project first.

```powershell
$py = './runtime/python/Scripts/python.exe'
$engine = 'C:/UnrealEngine/UE_5.5'
& $py integrations/unreal/prepare_project.py --project C:/Projects/MyGame/MyGame.uproject --engine $engine --destination data/my-game-trial
./integrations/unreal/build.ps1 -Engine $engine -HostProject data/my-game-trial/MyGame.uproject
```

## Declare the UI cases {#cases}

Use `examples/unreal/ui-material-scene-plan.v1.json` as the plan. `rendering.capture_source: ui_material` draws a UI-domain Material as a Slate `SImage` through `FWidgetRenderer`. Each case declares ID, width, height and RGBA tint in [0,1]. To freeze game time, give every case `time_seconds` in [0,3600]; mixed timed/untimed cases are rejected. World camera transforms/FOV and world renderer flags do not belong in this profile.

## Isolate the Material {#material-only}

`examples/unreal/ui-material-only-plan.v1.json` sets an empty `map` and `rendering.material_only: true`. It loads only the target Material and dependencies, avoiding unrelated target-map Material compilation. It still starts the real editor RHI and Slate renderer. The receipt must acknowledge `material_only: true` and `target_map_loaded: false`. A cold engine can still spend time compiling global shaders.

Capture using `unreal-scene-capture`, select actual jobs with `unreal-jobs`, then follow [scene validation](doc:unreal-scenes#validation). The exercised types are `TSlateMaterialShaderPSDefault` and non-instanced `TSlateMaterialShaderVSfalse`; check the actual inventory. Missing required assets fail capture. Optional missing references are recorded, and appearing later requires recapture.

**Expected result:** stable declared SImage cases, a visible probe, a correct candidate accepted and an incorrect candidate rejected. Named UE 5.5.4 trials cover D3D12 and Vulkan SM5/SM6 on RTX 3090 and AMD integrated graphics. They do not reproduce complete widgets, uncontrolled realtime behaviour, instanced UI shaders or mobile UI.


# Start an Unreal shader experiment

The optional plugin and bridge keep engine types outside the standalone core. A compiler capture preserves the shader family, stage, permutation, vertex factory, pipeline and exact engine/compiler-build identity. It is not automatically a portable GPU replay.

## Prepare the host and capture {#capture}

Use your licensed Unreal installation and the supplied host or a private project copy. Build the plugin with the matching engine:

```powershell
./integrations/unreal/build.ps1 -Engine C:/UnrealEngine/UE_5.5
$py = './runtime/python/Scripts/python.exe'
$ue = 'C:/UnrealEngine/UE_5.5'
$hostProject = (Resolve-Path integrations/unreal/Host/ShaderForgeHost.uproject).Path
& $py app/cysf.py unreal-capture catalog --engine $ue --host-project $hostProject --destination data/ue-catalog
& $py app/cysf.py unreal-capture global --shader-type FCysfSmokeCS --engine $ue --host-project $hostProject --destination data/ue-job
& $py app/cysf.py unreal-import data/ue-job --destination data/ue-experiment
& $py app/cysf.py unreal-prepare data/ue-experiment --strategy redundant_math
```

**Expected result:** a native capture and an experiment with its exact context. Submit complete preprocessed candidate HLSL using `unreal-propose ... --engine ... --host-project ...`; inspect with `unreal-inspect` and export with `unreal-export`. Native compilation alone does not establish output correctness.

## Select a target deliberately {#targets}

Global explicit-target capture uses null RHI and a declared format, independent of an editor GPU. Defaults are `PCD3D_SM6` or Vulkan SM5/SM6; `--shader-format` takes priority, including Android formats. Check permutation applicability and compiler module availability. A listed format is not proof that the GPU or SDK can execute it.

UE 5.5, 5.6, 5.7 and 5.8 plugin build/load and Global capture/compile have been exercised. Scene/cook qualifications remain tied to their named engine versions. Recapture after a build identity changes.

## Match a workload {#workloads}

Use `unreal_workloads` to discover available validation adapters. Controlled compute/raster/Material fixtures exercise declared ABIs. [Scene validation](doc:unreal-scenes) checks selected resident shaders; [Slate UI](doc:unreal-ui) uses its own profile. Native compile batches and scene suites retain explicit job/variant selections; they do not infer scene coverage from a shader catalogue.

## Inspect Material assets {#assets}

Asset inventory reports maps, Mesh component materials and post-process blendables. Select an actual native compiler job with its type/stage/permutation/vertex factory. Inventory membership does not prove that the material contributes to a view. Generated Material evaluation can first use [differential replay](doc:unreal-materials#differential), then needs native host validation. Durable application uses the separate [source-engine cook path](doc:unreal-cook).
