# HLSL function discovery and reuse


[Current user manual · English](../../Documentation/Documentation.html#/en/functions/discovery) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/functions/discovery)

CyShaderForge indexes functions while loading saved projects in CyUI, preparing
agent context, and processing standalone or Unreal shader variants. It also offers
explicit CLI and CyToolsCore SDK/MCP operations. Discovery runs on the CPU and
does not compile, contact an AI provider, or execute a GPU workload.

The detector identifies:

- Exact lexical definitions across files, ignoring whitespace and comments.
- Definitions with renamed function, parameter and ordinary local variable names.
- Similar functions whose operations, constants or other tokens differ.
- Static call sites, including a function defined once and called fifty times.
- Source locations and separate dependency/compiler context fingerprints.

These are discovery categories. A similarity score does not validate an
optimization, transfer a performance result, or authorize replacing source.

## CLI

```powershell
runtime/python/Scripts/cysf.exe functions-scan app/demo/functions/repeated.hlsl
runtime/python/Scripts/cysf.exe functions-query --query Evaluate00
```

The example contains fifty renamed definitions and fifty calls to `Evaluate00`.
It is a static discovery fixture, not a performance benchmark. A name query finds
indexed definitions; a function or renamed-group SHA-256 selects an exact group.
Results include occurrences, line numbers, callers and related definitions.

`functions-scan` accepts one or more explicit files, directories, project JSON
files or verified Unreal `capture.json` manifests. Directories select `.hlsl`,
`.hlsli`, `.ush` and `.usf` files. Project manifests select declared source files
and includes; capture manifests are verified and preserve their native context.
No shader dependency is downloaded and no project or engine is copied.

Use `--context-file compiler-context.json` to add known definitions, compiler
flags or other context to an explicit scan. Select an index globally with
`--function-index-dir DIRECTORY`, or set `CYSF_FUNCTION_INDEX_DIR`. The default
is `data/function-index/functions.sqlite3`, outside temporary job workspaces.

Each scan is limited to 512 files, 32 MiB of input and 2 MiB per HLSL source.
Large inventories can be submitted as explicit batches. The catalogue database
defaults to a 32 MiB SQLite page limit; rollback journals may temporarily require more
space. Set `CYSF_FUNCTION_INDEX_MAX_MIB` explicitly to choose a larger catalogue
(up to 1024 MiB), or keep separate index directories for different projects.
The limit never increases automatically. Automatic discovery reports an error if a limit is reached and leaves
the original compiler/validation workflow available. An explicit scan returns
the error instead of silently omitting files.

## SDK and MCP

The operations are `functions_scan` and `functions_query`, exposed through MCP
as `op_functions_scan` and `op_functions_query`. They use the ordinary CyToolsCore
session/job lifecycle and do not acquire a GPU worker.

```python
from cyshaderforge.identity import local_actor
from cyshaderforge.tool import create_runtime

with create_runtime("C:/Trials/jobs", function_index_dir="C:/Trials/functions") as runtime:
    actor = local_actor(runtime)
    session = runtime.create_session(actor, temporary=False)["sessionId"]
    job = runtime.submit(actor, session, "functions_scan", {
        "sources": ["C:/Trials/mobile/capture.json"]
    })
    # Poll runtime.get_job(actor, job["jobId"]) until terminal, as for other jobs.
```

Query parameters are `query` (name substring, exact function ID or renamed-group
ID), `limit` (1–100, default 20) and `minimum_similarity` (0.8–1, default 0.85).
The scan operation returns a saved report path as well as its structured report.
Queries reference the last indexed source hashes and locations; rescan changed
sources before using a match. `source_available` indicates whether the referenced
file still exists, without certifying that its bytes are unchanged. Renamed/similar neighbors and location samples are
bounded to keep responses manageable. A group occurrence count is not a GPU
execution count and can include separate immutable experiment versions.

For a separate MCP server, configure `CYSF_FUNCTION_INDEX_DIR` in that server's
environment when choosing a custom index. A client process's environment is not
necessarily forwarded by its MCP launcher. The index persists after
`cy_finish_task` removes temporary experiment workspaces.

## Automatic integration

- CyUI schedules discovery when a saved project is opened or saved. Its
  **Fonctions HLSL** tab shows identical/renamed/near functions, repeated calls,
  occurrences and a name search. The source view also displays a compact summary.
  Unsaved editor text is not substituted into an on-disk analysis.
- Standalone `compile`, `run`, `candidate` and `propose` save a `functions.json`
  report alongside their compilation/variant artifacts.
- `unreal_import` discovers the captured functions; `unreal_propose` discovers
  each source before native compilation, preserving the capture context.
- `unreal_compile_batch` discovers each frozen original/candidate pair and saves
  its report beside the native compilation inputs.
- `prepare`, `unreal_prepare` and the built-in optimization loop add
  `prompt.function_reuse` to the agent context. This points agents to repeated
  groups and the query operation so they can study one representative first.

Transformation memory remains separate: it records tested changes, outcomes and
scores. The function index discovers where those changes may be relevant. It
does not automatically rewrite all similar functions or inherit their tests.

## Identity and implementation limits

The lexer preserves numeric literals, arithmetic operators, precision types,
attributes and field names. It skips comments and respects quoted literals and
balanced function bodies. It discovers ordinary functions, overloads, namespaces
and struct methods, with physical source line numbers. Constructor/operator and
unusual macro-generated declarations are not a complete compiler AST model.

Exact fingerprints include the qualified name, signature and body tokens.
Renaming fingerprints normalize recognized parameter/local/self names while
retaining types, constants, member names and external symbols. They are candidate
matches; the pass does not implement complete scope/type resolution.

Context fingerprints include globals, non-line preprocessor directives, supplied
compiler metadata and transitive in-file callees. Recursion terminates through a
visited set. Every matching overload is conservatively included because overload
resolution requires the compiler. External calls/includes and unexpanded
preprocessor conditions remain explicit limits; incomplete dependencies are
marked rather than treated as a reusable validation certificate. Prefer the
captured/preprocessed HLSL for Unreal jobs.

Near matching uses both original and renamed token views and their shingles, indexed through up to 64
candidate features/neighbors per new definition. The similarity score combines
token multiplicity and ordered shingles, keeping the strongest of the two views
so that moving a declaration does not depend solely on renaming order. It is bounded candidate discovery,
not an exhaustive semantic comparison of every possible function pair. The
summary shows at most twenty groups/pairs and five example locations per group;
use queries to inspect a specific group.

The SQLite catalogue deduplicates normalized function content and call lists.
Occurrences store source references and context hashes rather than whole shader
copies. Unchanged files reuse their indexed analysis. Edited files replace their
old occurrences atomically; unused definitions and similarity edges are pruned.
Cancelled or failed batches roll back.

The [function-first workflow](FUNCTION_FIRST_WORKFLOW.md) adds per-function test
fixtures, a reusable replacement library, Material input/expression planning and
SPIR-V metrics to this discovery index.
