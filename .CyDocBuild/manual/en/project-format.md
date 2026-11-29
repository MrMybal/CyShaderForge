---
id: project-format
title: Describe a portable shader project
description: Declare complete resources, input cases, numerical constraints and pipeline state.
section: Reference
order: 60
revision: 1
previous: experiments
next: pipelines
---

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
