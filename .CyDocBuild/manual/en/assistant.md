---
id: assistant
title: Use the assistant, CLI and MCP
description: Connect a tool-capable model or external client and follow asynchronous jobs to completion.
section: Automation
order: 20
revision: 4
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
