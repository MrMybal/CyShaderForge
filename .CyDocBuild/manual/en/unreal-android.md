---
id: unreal-android
title: Validate cooked Unreal shaders on Android
description: Choose an APK workload, declare its inputs and retain native readbacks on Quest.
section: Android and Quest
parent: quest
order: 41
revision: 1
previous: quest
next: campaigns
---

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
