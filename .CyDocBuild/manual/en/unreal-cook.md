---
id: unreal-cook
title: Apply a validated source override
description: Use a matching source engine, retain rollback and audit the exact compiled job during cook.
section: Unreal Engine
parent: unreal
order: 34
revision: 1
previous: unreal-materials
next: quest
---

## Source engine requirement {#source-engine}

Installed engines can capture, compile and run supported editor validation. Automatic interception and cook substitution require the supplied RenderCore extension **compiled into a private source engine**. The plugin refuses installation when that extension is absent. Installing the plugin cannot activate hooks missing from the engine binary.

Generate the patch with `integrations/unreal/generate_engine_patch.py`, review/apply it in the private engine copy, then rebuild the editor, ShaderCompileWorker and host with the same revision. The generator checks 5.5–5.8 source anchors and does not modify an installed engine. Build.version and RenderCore identities bind captures and overrides; recapture/revalidate after changing the build.

On UE 5.5, `r.ShaderCompiler.JobCache=1` is required so preprocessing reaches the hook. The plugin refuses dependent operations when preprocessing is unavailable. UE 5.6–5.8 preprocess before worker submission and do not require this cache guard.

## Stage, install and roll back {#overrides}

1. Capture the exact cook job and compile the candidate in that context.
2. Validate the selected variant through its representative host workload. Keep the validation ID and probe evidence where required.
3. Use `unreal-stage EXPERIMENT VARIANT NEW_PACKAGE --validation-id VALIDATION_ID` to prepare a reviewable package.
4. Review the final source and identities. `unreal-override-install PACKAGE --engine ENGINE --host-project UPROJECT` installs a persistent project override with a transaction receipt.
5. `unreal-override-rollback --host-project UPROJECT --transaction TRANSACTION_ID` restores the transaction's previous state.

An override is indexed by exact source/context/permutation, not a general text replacement. Runtime resident-binary substitution is a different mechanism and does not install a durable source change.

## Audit the cook {#cook}

Use `unreal-cook MAP --engine ENGINE --host-project UPROJECT --capture-filter FILTER --destination NEW_DIRECTORY`. A precise filter bounds captures but does not narrow the requested cook. Android uses `--target-platform Android_ASTC` and the project's mobile configuration.

Retain cook logs, captures, audit events and output hashes. Check that the intended context was actually applied. Missing counters remain unknown (`null`), distinct from zero. A timeout keeps logs and a timeout record, not a successful cook receipt. `validation_only` changes remain validation-only even when a cook can exercise them.

The named UE 5.5 source Global compute roundtrip includes an audited recook and the selected shader in a packaged game on NVIDIA/AMD. The Mesh Material BasePass pixel path includes scene checks and audited recook; this does not supply packaged-game scene proof for arbitrary materials. Validate the final host workload independently.
