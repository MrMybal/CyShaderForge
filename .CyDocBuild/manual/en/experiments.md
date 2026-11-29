---
id: experiments
title: Explore, resume and export variants
description: Keep a trustworthy reference while branching from useful intermediate transformations.
section: Experiments
parent: desktop
order: 11
revision: 1
previous: desktop
next: project-format
---

## Reference and branches {#history}

An experiment snapshots source, dependencies, tests and execution identity. Keep the reference fixed. `prepare` assembles context for a chosen strategy; `candidate` reads a complete candidate file, while `propose` accepts the proposal through the shared operation interface. Use `--parent VARIANT_ID` to explore from an intermediate variant. The history keeps each parent, source change, validation decision and measurements, including unsuccessful attempts.

Choose numerical permissions in the project before running. Precision changes, approximations and thread-group changes must satisfy the declared constraints. A textual token check does not establish mathematical equivalence; the fixtures and specialised validation define the tested scope.

## Resume an existing experiment {#resume}

Open its directory in the desktop or run `inspect EXPERIMENT`. Continue with the same backend, device and retained implementation/compiler context. If identities or immutable files differ, create a new experiment or recapture the host context rather than editing the saved evidence. Cancellation keeps the attempt history; wait for the worker to stop before resuming.

## Export before cleanup {#export}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

The selected source, includes, tests, raw measurements, reports and history accompany the result. `checksums.json` checks package integrity. `integration-result.json` carries the variant/parent, original and proposed identities, source/patch/report paths and host metadata.

A patch is relative to the variant's parent. Applying the last patch directly to the original is incorrect for a multi-step branch. A connector should use the final selected source and the correct base hash, show the diff, preserve a backup and reject conflicts. See [host integration](doc:integration#host).

MCP task workspaces are temporary. Export to a persistent directory **before** `cy_finish_task`. Reopen that export after cleanup; a completed MCP call alone is not a completed GPU job.
