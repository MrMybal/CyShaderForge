---
id: memory
title: Use transformation memory
description: Retain recipes and evidence without confusing correctness with performance wins.
section: Experiments
parent: desktop
order: 14
revision: 1
previous: functions
next: assistant
---

## Recipes and observations {#recipes}

The local memory stores reusable recipes and the evidence of their applications. Candidate/proposal operations record outcomes automatically. An explicit `transformation` supplies an immutable key, title, strategy, recipe, preconditions and scope. Without it, an `observed-*` entry retains the supplied description or exact patch; the application does not infer that two edits are the same recipe.

Reuse a key only for exactly the same definition. A new approximation, precondition or operation needs a new key. Strategy names include `loop_unroll`, `texture_fetch_reduction`, `branch_restructuring`, `uniform_specialization`, `precision_reduction`, `math_approximation` and `manual`. Precision reduction requires permission; approximation requires a nonzero tolerance. Preconditions still require review.

## Recover and inspect evidence {#evidence}

`memory_record` can import an existing non-original variant, including retained timeout/cancellation results, if its immutable source, inputs and artifacts still match. It does not repeat a GPU trial. If memory recording failed after a trial, the experiment history remains available for retry.

The memory keeps source/artifact identities, configurations and outcomes. A correctness-only host result stays distinct from a stable measured win. Different GPU/driver/backend/scene configurations are not merged into a universal score. `prepare` and `unreal_prepare` provide bounded relevant hints to agents.

## Storage and export {#storage}

In a checkout the default directory is `data/transformation-memory`; installed copies use their user data directory. Override it with `CYSF_MEMORY_DIR`, `--memory-dir`, or the SDK's `memory_dir`. It is outside temporary MCP workspaces. `memory.json` and referenced evidence are authoritative; `memory.index.sqlite3` is a derived, rebuildable index. Concurrent writers can return `Busy`; retry after the other writer finishes.

Use the memory operations exposed by `list-operations` and `describe-operation` to query and export a dataset. No trained model is bundled, and this memory does not train a model or upload data on its own.
