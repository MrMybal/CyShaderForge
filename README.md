<table width="100%">
  <tr>
    <td width="300" align="left" valign="top">
      <a href="Documentation/Documentation.html#/en/overview">User manual</a><br>
      <a href="https://github.com/MrMybal/CyShaderForge">Source repository</a><br><br>
      <a href="README.md">English</a> · <a href="README.fr.md">Français</a>
    </td>
    <td width="400" align="center" valign="middle"><strong>CyShaderForge</strong></td>
    <td width="300" align="right" valign="top">
      <a href="LICENSE"><strong>GPL-3.0-only</strong></a><br>
      <a href="CHANGELOG.md"><strong>0.21.0</strong></a><br>
      Windows x64 · D3D12 / Vulkan
    </td>
  </tr>
</table>

# CyShaderForge

**AI-assisted HLSL shader experiments with real GPU validation, reproducible measurements and Unreal Engine integration.**

Start with an existing shader, its resources and correctness requirements. Compile proposed transformations, compare their outputs, measure eligible candidates and export a chosen result. Every attempt stays in a resumable experiment, including rejected candidates and useful intermediate steps. Exported shaders run without an AI model.

Version **0.21.0** uses **CyUI 1.3.0** for the desktop and **CyMCPSDK 0.8.0** for its operation catalogue, integrated assistant and MCP. See the [release notes](CHANGELOG.md) and [support limits](Documentation/Documentation.html#/en/pipelines/support) for the actual scope.

Open [Documentation/Documentation.html](Documentation/Documentation.html#/en/overview) locally after downloading/extracting the repository or installing the app. Keep its entire `DocData/` folder beside it. The CyDoc **0.2.0** reader provides complete English/French editions, search, a topic tree, diagrams and an interactive architecture graph without a server. A GitHub file preview does not execute this reader.

## What it does

- Execute supported compute, graphics and ray-tracing workloads on actual hardware.
- Declare buffers, textures, samplers, constants, dispatches/draws, fixtures, tolerances and allowed transformations in a versioned project.
- Reject incorrect outputs before performance comparisons; retain raw samples, errors and acceptance/rejection reasons.
- Branch from intermediate variants, compare sources and export selected results with resumable history.
- Discover repeated, renamed and similar HLSL functions and retain reviewed replacements and transformation recipes per configuration.
- Work through the desktop, CLI, SDK, integrated assistant or external MCP clients. No trained model is bundled.

Start with the [first experiment](Documentation/Documentation.html#/en/quickstart), then read [validation and timings](Documentation/Documentation.html#/en/results). Compilation, correct outputs and a measured improvement are separate outcomes. A local shader result does not establish a whole-game gain.

## Unreal Engine

The optional integration includes an Editor plugin, compiler bridge, native job capture, scene validation, persistent source overrides with rollback and a private cooked qualification harness. Unreal engine types stay outside the standalone core.

Plugin build/load and native Global capture/compile have been exercised on **UE 5.5–5.8**. Named **UE 5.5.4** desktop scenarios cover Global and Mesh Material vertex/pixel, lit/post-process materials and Slate UI. The Slate trials include D3D12 and Vulkan SM5/SM6 on RTX 3090 and AMD integrated graphics. These results do not qualify every scene or engine version.

The source-engine Global compute path includes a real cook, audited substitution and selected shader in a packaged game; the Mesh Material path includes scene validation and audited recook. Cook substitution requires the supplied **RenderCore extension compiled into a source engine**. Installed builds support the documented capture/compile/editor replay paths, while additional shader-map providers, vertex factories and scenes need their own qualification.

An **Android ARM64 Vulkan runner** executes supported standalone fixtures on an authorised Quest through ADB. A separate **Unreal Android/OpenXR harness** checks cooked Global, declared buffer/texture and Material scenarios on Quest 3. Camera/HDR/temporal plans and resumable mixed campaigns keep exact inputs and identities. Correctness-only mobile validations grant no measured gain or production-cook authorisation.

- [Unreal starting point](Documentation/Documentation.html#/en/unreal)
- [Scene and Slate UI validation](Documentation/Documentation.html#/en/unreal-scenes)
- [Material profiles](Documentation/Documentation.html#/en/unreal-materials)
- [Source overrides and cook](Documentation/Documentation.html#/en/unreal-cook)
- [Standalone Quest](Documentation/Documentation.html#/en/quest) and [Unreal Android](Documentation/Documentation.html#/en/unreal-android)
- [Suites and campaigns](Documentation/Documentation.html#/en/campaigns)

---

## Build on Windows

For an installed copy, use the trusted CyInstaller offline setup and an empty destination. **Options → Check for updates** opens the installed update engine. [Installation, data locations and recovery](Documentation/Documentation.html#/en/installation) explains both installed and checkout layouts.

The default is `%LOCALAPPDATA%\Programs\CyShaderForge`; another writable directory or drive can be selected. The shortcut and uninstall entry use the product name. Existing installations stay at their recorded location. Follow [directory choice and supported relocation](Documentation/Documentation.html#/en/installation/directory) to move an installed copy while preserving its data.

For a source build you need Windows x64, Python 3.11+, Visual Studio 2022 with C++ development tools, CMake, a Windows SDK with DXC and a suitable GPU driver. CyMCPSDK, CyUI and TLS-capable libcurl are build dependencies; static x64 Schannel libcurl is preferred.

```powershell
git clone https://github.com/MrMybal/CyShaderForge.git
cd CyShaderForge
powershell -ExecutionPolicy Bypass -File app/scripts/setup.ps1
.\CyShaderForge.exe
```

Setup prepares the local Python, pinned dependencies, checksum-verified SPIR-V DXC, native workers and demos. Run it on each machine. Rebuild with `app/scripts/build.ps1`. The build prefers a sibling CyMCPSDK checkout; use `-CyMCPSDKRoot` or `-CurlRoot` for explicit paths. The fallback SDK revision is `721df76`. Versions are recorded in [dependencies.lock.json](app/dependencies.lock.json) and [requirements.lock.txt](app/requirements.lock.txt). Code Mode is built and enabled by default; `-CodeMode:$false` and `CYSF_MCP_CODE_MODE=0` disable it; `-Insight` enables shared application tracing.

## Run a complete demonstration

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend d3d12 -Adapter 0
# Vulkan uses its own device list:
& $py app/cysf.py devices --backend vulkan
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend vulkan -Adapter 0
```

Use an adapter index returned by that backend. The demo checks the original against an independent CPU oracle, accepts a correct loop-unrolled candidate, rejects an incorrect candidate and exports the correct result to a fresh directory. A correct variant may have no speedup. The [step-by-step tutorial](Documentation/Documentation.html#/en/quickstart/steps) also shows manual commands. The installed CLI uses `runtime/python/python.exe`; source commands use `runtime/python/Scripts/python.exe`.

For Android, build with `app/scripts/build-android.ps1` and run `app/scripts/demo-quest.ps1` after authorising ADB. The [Quest guide](Documentation/Documentation.html#/en/quest) covers SDK/NDK requirements and execution targets.

## Integrated assistant and MCP

The [Python SDK example](app/scripts/sdk_example.py) shows the application job loop without a model provider.

The shared catalogue contains **79 operations**, including **16 controls for the open desktop**. The Assistant tab supports a tool-capable API or Ollama; enable changes for a message to allow writes. It can open projects/experiments, edit and save drafts, switch tabs and control jobs. Supply a CyUEMCPSDK editor configuration to use a running Unreal editor under the `editor` category (`editor_` in the legacy full catalogue).

```powershell
& $py app/cysf.py list-operations
& $py app/cysf.py describe-operation desktop_run
& $py app/tool.py sdk-version
```

Launch `CyShaderForge.exe --mcp-port 8766` and connect to `http://127.0.0.1:8766/mcp`. The default `free` profile needs no token or extra confirmation. Discovery metadata is available at `/.well-known/cymcp`. For token and identity permissions use `CYSF_MCP_TOKEN` with `--mcp-profile protected_access`. [Connection profiles and job lifecycle](Documentation/Documentation.html#/en/assistant) explains all four profiles and stdio.

MCP starts with a compact gateway: `cy_tools_search({view:"categories"})` lists categories and counts, then `cy_tools_describe` loads a selected schema. `cy_tools_call` invokes names such as `functions.scan` and `jobs.submit.run`; poll `jobs.get_job` and export wanted outputs before `tasks.finish_task`. Native `grep` filters retained results with context and pagination, without repeating commands. `cy_tools_execute` and on-demand guide/manual discovery are enabled by default. `CYSF_MCP_CODE_MODE=0` and `CYSF_MCP_DOCUMENTATION=0` disable them individually. `CYSF_MCP_DEFERRED_TOOLS=0` restores original MCP names for older clients. Adapt [mcp.example.json](app/mcp.example.json) to absolute paths and see the [integration options and examples](app/docs/CYMCP.md). The optional `optimize` connector uses `CYSF_LLM_URL`, `CYSF_LLM_MODEL` and optionally `CYSF_LLM_API_KEY`; MCP does not require it.

## Correctness and measurement

Integer comparisons are exact. Floating-point comparisons use `abs(actual-reference) <= absolute_tolerance + relative_tolerance*abs(reference)`, with a declared nonfinite policy. Tests define the verified input domain.

Standalone timings retain GPU timestamps, warmups, raw samples, medians, dispersion and alternating paired runs. Compilation, initialisation and host transfers stay separate. Non-comparable intervals retain `null` gains. Hardware, driver, compiler, backend and conditions stay attached to each result. [Interpret results](Documentation/Documentation.html#/en/results) before making a performance claim.

## Tests and qualification

See [supported pipelines and limits](Documentation/Documentation.html#/en/pipelines/support) and the existing [qualification reference](app/docs/UNREAL_VALIDATION.md) for the named scope. Other GPUs, operating systems, engine versions, permutations and mobile scenes require separate qualification. Detailed engineering references and reproducible development procedures remain under `app/docs/`; historical sections describe their original versions.

## Project structure and documentation

| Path | Purpose |
| --- | --- |
| `app/cyshaderforge/` | Core, schemas, history, memory and shared operations |
| `app/native/` | Isolated D3D12/Vulkan workers and launcher |
| `app/desktop.py` | CyUI desktop interface; Help/F1 opens the current manual topic |
| `app/demo/`, `examples/` | Deterministic fixtures and integration examples |
| `integrations/unreal/` | Plugins, private engine-extension generator and harness tools |
| `app/scripts/`, `app/tests/` | Build and qualification tools |
| `Documentation/` | Complete offline reader to distribute |
| `.CyDocBuild/` | Documentation sources/tooling, excluded from the application payload |

[Troubleshooting](Documentation/Documentation.html#/en/troubleshooting) starts with symptoms, checks and expected recovery. English and French manual pages share stable IDs and explicit section anchors. Existing technical Markdown paths and headings remain valid.

---

## Dependencies and license

CyShaderForge is [GPL-3.0-only](LICENSE), copyright 2026 Cyberalien. Third-party components keep their own licences. The table is an index; retain the complete [distribution notices](LICENCES/SOURCES.md).

| Library · source | Licence · terms | Use / scope |
| --- | --- | --- |
| [CyMCPSDK](https://github.com/MrMybal/CyMCPSDK) | [MIT and component notices](LICENCES/CyMCPSDK/THIRD_PARTY_NOTICES.md) | Operation registry, MCP and assistant; includes libcurl notices |
| [CyUI](https://github.com/MrMybal/CyUI) | [MIT / bundled notices](LICENCES/SOURCES.md) | Desktop; JetBrains Mono has SIL OFL 1.1 terms |
| [CyInstaller](https://github.com/MrMybal/CyInstaller) | [MIT / bundled notices](LICENCES/SOURCES.md) | Per-user setup and update engine |
| [DXC](https://github.com/microsoft/DirectXShaderCompiler) | [Microsoft/LLVM notices](LICENCES/SOURCES.md) | Shader compilation |
| [Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers) / [SPIRV-Reflect](https://github.com/KhronosGroup/SPIRV-Reflect) | [Apache-2.0/MIT per-file terms / Apache-2.0](LICENCES/SOURCES.md) | Native declarations and reflection |
| [nlohmann/json](https://github.com/nlohmann/json) | [MIT](LICENCES/SOURCES.md) | Native JSON |
| Python and Python packages | [PSF and package notices](LICENCES/SOURCES.md) | Bundled runtime; imgui-bundle includes Dear ImGui and other components |
| [CyDoc 0.2.0](https://github.com/MrMybal/CyDoc/tree/9837f815cdaa67e3206f68e15d04f4700f040dbf) | [MIT](Documentation/DocData/notices/CyDoc-MIT.txt) | Offline documentation reader; Node.js is only needed to generate it |

Unreal Engine is supplied separately under Epic's applicable licence. No engine checkout/distribution is included. [CyGPUInspector](https://github.com/MrMybal/CyGPUInspector) was evaluated separately; none of its code or binaries is incorporated.

<details>
<summary>Detailed engineering references</summary>

- [CYINSTALLER.md](app/docs/CYINSTALLER.md)
- [QUEST.md](app/docs/QUEST.md)
- [UNREAL_ANDROID.md](app/docs/UNREAL_ANDROID.md)
- [HLSL_FUNCTION_INDEX.md](app/docs/HLSL_FUNCTION_INDEX.md)
- [SUPPORT_MATRIX.md](app/docs/SUPPORT_MATRIX.md)
- [UNREAL.md](app/docs/UNREAL.md)
- [UNREAL_SCENES.md](app/docs/UNREAL_SCENES.md)
- [UNREAL_UI_MATERIALS.md](app/docs/UNREAL_UI_MATERIALS.md)
- [UNREAL_SCENE_SUITES.md](app/docs/UNREAL_SCENE_SUITES.md)
- [UNREAL_COOK.md](app/docs/UNREAL_COOK.md)
- [UNREAL_ASSET_AUDIT.md](app/docs/UNREAL_ASSET_AUDIT.md)
- [UNREAL_MATERIAL_DIFFERENTIAL.md](app/docs/UNREAL_MATERIAL_DIFFERENTIAL.md)
- [UNREAL_SOURCE_BUILD.md](app/docs/UNREAL_SOURCE_BUILD.md)
- [UNREAL_ANDROID_MATERIAL.md](app/docs/UNREAL_ANDROID_MATERIAL.md)
- [UNREAL_ANDROID_SCENARIOS.md](app/docs/UNREAL_ANDROID_SCENARIOS.md)
- [UNREAL_ANDROID_POST_PROCESS.md](app/docs/UNREAL_ANDROID_POST_PROCESS.md)
- [CYMCP.md](app/docs/CYMCP.md)
- [TRANSFORMATION_MEMORY.md](app/docs/TRANSFORMATION_MEMORY.md)
- [UNREAL_SCENE_SUITES.md#executed-qualification](app/docs/UNREAL_SCENE_SUITES.md#executed-qualification)
- [QUEST.md#reproduce-the-qualification](app/docs/QUEST.md#reproduce-the-qualification)
- [examples/unreal/android-post-process-tonemapper-plan.v1.json](examples/unreal/android-post-process-tonemapper-plan.v1.json)
- [UNREAL_ANDROID_TEMPORAL.md](app/docs/UNREAL_ANDROID_TEMPORAL.md)
- [UNREAL_ANDROID_CAMPAIGNS.md](app/docs/UNREAL_ANDROID_CAMPAIGNS.md)
- [UNREAL_ANDROID_BUFFERS.md](app/docs/UNREAL_ANDROID_BUFFERS.md)
- [UNREAL_ANDROID_TEXTURES.md](app/docs/UNREAL_ANDROID_TEXTURES.md)
- [ARCHITECTURE.md](app/docs/ARCHITECTURE.md)
- [PROJECT_FORMAT.md](app/docs/PROJECT_FORMAT.md)
- [PROJECT_FORMAT_V2.md](app/docs/PROJECT_FORMAT_V2.md)
- [VULKAN.md](app/docs/VULKAN.md)
- [INTEGRATION.md](app/docs/INTEGRATION.md)

</details>

## Windows downloads

- [Offline installer](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-setup.exe)
- [Complete portable archive](https://github.com/MrMybal/CyShaderForge/releases/download/v0.21.0/CyShaderForge-0.21.0-win-x64-portable.zip)
- [Release files](https://github.com/MrMybal/CyShaderForge/releases/tag/v0.21.0)

The repository is private: manual downloads require GitHub access. Automatic checks/downloads need release assets accessible without authentication; no GitHub token is embedded. This release uses the configured GitHub repository, HTTPS and SHA-256, without a cryptographic release signature. Existing Ed25519 installations refuse an ordinary downgrade to this verification mode; follow the [migration instructions](Documentation/Documentation.html#/en/installation/trust-migration). Portable copies use their own `_cyinstall/` engine and preserve `data/`, including `data/settings`.
