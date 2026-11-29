---
id: integration
title: Integrate a host application
description: Export an explicit portable context and apply a reviewed result with source identity checks.
section: Reference
parent: project-format
order: 62
revision: 1
previous: pipelines
next:
---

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
