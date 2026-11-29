---
id: troubleshooting
title: Resolve an unexpected result
description: Start from the symptom, check its cause and recognise a successful correction.
section: Help
order: 70
revision: 1
previous: campaigns
next:
---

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
