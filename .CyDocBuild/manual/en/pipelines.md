---
id: pipelines
title: Choose a backend and pipeline
description: Match the workload to actual GPU capabilities and the supported resource contract.
section: Reference
parent: project-format
order: 61
revision: 1
previous: project-format
next: functions
---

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
