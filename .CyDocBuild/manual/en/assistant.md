---
id: assistant
title: Use the assistant, CLI and MCP
description: Connect a tool-capable model or external client and follow asynchronous jobs to completion.
section: Automation
order: 20
revision: 1
previous: memory
next: unreal
---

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

For a running Unreal editor, supply the configuration exported by CyUEMCPSDK in **Configuration MCP Unreal** or `--unreal-mcp-config`. The selected editor's tools appear under `editor_`. This connection is distinct from the standalone GPU workers and needs the corresponding editor running.

## Connect an external MCP client {#mcp}

Launch `CyShaderForge.exe --mcp-port 8766`. In the default **Free** profile connect to `http://127.0.0.1:8766/mcp` without a token. Registered operations are available without extra confirmation. The listener binds to loopback and validates arguments in every profile. `/.well-known/cymcp` publishes discovery metadata, including token requirements.

To require a token and identity permissions, set `CYSF_MCP_TOKEN` and launch with `--mcp-profile protected_access`. Explicit profile choices are saved per data directory. The profiles are `free` (no token or operation restrictions), `local_controlled` (operation permissions without a token), `token_only` (token without operation restrictions) and `protected_access` (both). Inspect the selected configuration before connecting.

The standalone stdio server starts with `runtime/python/Scripts/python.exe app/tool.py --data-dir data/mcp mcp`. Adapt `app/mcp.example.json` to absolute paths in your installation. The CLI can connect to an open window through `--connect http://127.0.0.1:8766/v1`.

## Follow the job lifecycle {#jobs}

1. Call `op_run` with the project/device inside `parameters`.
2. Poll the returned job with `cy_get_job` until terminal.
3. Call `op_prepare`, generate complete HLSL, then submit `op_propose` with parent/change metadata.
4. Wait again; inspect validation and measurements before the next branch.
5. Export to a persistent directory before `cy_finish_task` removes temporary files.

An optional HTTP model connector for `optimize` uses `CYSF_LLM_URL`, `CYSF_LLM_MODEL` and optionally `CYSF_LLM_API_KEY`. It is separate from MCP. No provider or model is required to run supplied candidates or use the exported shaders.
