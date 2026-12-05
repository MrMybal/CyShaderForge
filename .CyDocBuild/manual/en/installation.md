---
id: installation
title: Install and update
description: Choose an installed Windows copy or prepare a development checkout.
section: Start here
parent: overview
order: 1
revision: 5
previous: overview
next: quickstart
---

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
