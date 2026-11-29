---
id: unreal-materials
title: Choose a Material validation profile
description: Separate controlled parameters and texture fixtures from native scene replay.
section: Unreal Engine
parent: unreal
order: 33
revision: 1
previous: unreal-ui
next: unreal-cook
---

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
