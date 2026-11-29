---
id: functions
title: Discover and reuse HLSL functions
description: Find repeated functions, build controlled fixtures and validate a reusable replacement.
section: Experiments
parent: desktop
order: 13
revision: 1
previous: pipelines
next: memory
---

## Discover without executing {#discovery}

Discovery runs on the CPU when loading saved projects, preparing context or processing variants; explicit scans also accept HLSL files, directories, project manifests and verified Unreal captures. It finds exact lexical definitions, renamed definitions, similar functions and static callers. Similarity is a discovery aid, not proof of equivalent behaviour.

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py functions-scan app/demo/functions/repeated.hlsl
& $py app/cysf.py functions-query --query Evaluate00
```

Results include occurrences, lines, callers and separate dependency/compiler context fingerprints. Scans do not download includes or copy an engine. Limits are 512 files, 32 MiB total and 2 MiB per source; batch larger inventories explicitly. `--function-index-dir` or `CYSF_FUNCTION_INDEX_DIR` chooses the persistent index. The default database size cap is 32 MiB; configure `CYSF_FUNCTION_INDEX_MAX_MIB` explicitly when needed.

## From a function to a reusable replacement {#reuse}

1. Use `functions-plan` to identify a target in a verified capture.
2. Create a fixture with `functions-fixture`, declaring parameter domains and deterministic inputs. Both versions receive the same saved bytes. Textures, opaque resources and derivatives require an explicit compute or pixel fixture.
3. Run the ordinary reference/candidate experiment. Preserve the signature, dependencies and numerical permissions.
4. Use `functions-record` with an explicit `contract.input_domain`. The candidate must be a valid direct child of the original whose only lexical edit is the selected function body. Saved outputs are independently checked again.
5. Query `functions-library`; `functions-apply` writes a new candidate for exact matches. Renamed or near matches require review. Compile and validate it in the target context.

Domains use `min`/`max`, cycling `values` or uint32 `bits` for encoded floats. Define valid divisors and normal/texture encodings. Fixtures allow up to 4096 rows and 2 MiB of source/input data; the retained library is capped at 32 MiB.

## Inspect before measuring {#spirv}

`spirv-inspect` compares raw SPIR-V or supported uncompressed Unreal containers, checking instruction boundaries and payload framing. It supplies byte size, instruction, branch and texture-read counts. It is not a semantic validator or a runtime estimate. Compilation may inline or remove functions; always measure the resulting complete workload. Reuse does not transfer a previous gain score or install an Unreal override.
