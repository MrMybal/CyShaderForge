# Function-first shader optimization


[Current user manual · English](../../Documentation/Documentation.html#/en/functions/reuse) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/functions/reuse)

CyShaderForge can plan work by shared functions, generate numeric fixtures, keep
tested replacements, and reapply those edits to complete shaders through
CyToolsCore SDK/MCP or the CLI. This keeps one function test project reusable
instead of rebuilding its wrapper for every Material occurrence.

1. `functions_plan` accepts verified Unreal capture manifests, portable projects,
   or HLSL files. It groups all exact functions and reports conservative entry
   and `CalcPixelMaterialInputs` call reachability. Overloads are pooled, and
   lexical reachability does not prove that an operation survives compilation.
   Material analysis lists preshader slots, texture coordinates, textures, vertex
   color use and repeated generated expressions. Runtime uniforms are not static
   constants unless an explicit project contract says so.
2. `functions_fixture` builds a batched numeric compute project from an exact
   function ID. Scalar, vector and matrix numeric inputs, return values and
   `out`/`inout` values are supported. Inputs use deterministic uint bit storage;
   float result buffers reject nonfinite outputs, and uint result views compare
   every result bit. The original and candidate use the same stored input bytes.
   Texture/resource/opaque struct functions and derivatives require explicit
   compute or pixel fixtures; they are never silently treated as pure math.
3. Run the project with the existing `run`/`prepare`/`propose` operations. Keep
   types, dependencies and arithmetic permissions. The ordinary experiment
   retains validation and paired GPU timings. Independent function timings are
   workload-specific and do not establish a game gain.
4. `functions_record` checks immutable sources/artifacts and independently
   compares the saved GPU outputs again. It accepts a valid direct child of the
   original whose only lexical edit is the selected function body, with the same
   signature. Provide an explicit `contract.input_domain`. The library retains
   original/candidate code, dependencies, cases, numeric rules, compiler/GPU
   context and outcomes. Reimporting an observation does not create another one.
   A correct but slower/intermediate function may be retained for exploration.
5. `functions_library` queries replacements; `functions_apply` writes a new
   candidate for exact matches while preserving surrounding code. Renamed/near
   matches require review. `prepare` and `unreal_prepare` expose bounded matching
   library hints to MCP/SDK agents. Applied edits require target compilation and
   validation; the library does not install overrides or transfer a gain score.
6. Examine the complete generated Material and its inputs, compile candidates in
   the native target context, and inspect SPIR-V before GPU measurement. DXC
   Vulkan compilation and native Unreal compile batches retain static metrics.
   `spirv_inspect` also compares existing raw SPIR-V or UE uncompressed Vulkan
   shader containers. It verifies instruction boundaries and a unique framed
   payload; it is not a semantic validator. Byte size, instruction counts,
   branches and texture reads are diagnostics, never runtime estimates. Compiler
   inlining, dead-code removal, register pressure and driver lowering affect
   execution. Identical binaries cannot substantiate an optimization gain.

```powershell
cysf functions-plan C:/Trials/Capture/capture.json
cysf functions-fixture C:/Trials/source.hlsl FUNCTION_ID C:/Trials/function --domains-file C:/Trials/domains.json
cysf run C:/Trials/function/project.cysf.json --execution-target android
cysf functions-record EXPERIMENT VARIANT FUNCTION_ID --contract-file C:/Trials/contract.json
cysf functions-library --function-id FUNCTION_ID
cysf functions-apply REPLACEMENT_KEY C:/Trials/Material.hlsl C:/Trials/candidate.hlsl
cysf spirv-inspect C:/Trials/candidate/shader.uebin --encoding uncompressed_rhi_shader_code_v1 --reference C:/Trials/original/shader.uebin --reference-encoding uncompressed_rhi_shader_code_v1
```

Domains are keyed by parameter name. Each accepts `min`/`max`, a cycling `values`
list, or a uint32 `bits` list for encoded float inputs. Min/max cases precede
seeded random rows. Declare nonzero divisor and valid normal/texture encodings as
needed. The fixture limit is 4096 rows and 2 MiB of source/input data. The function
library lives under the configured function index's `library/` directory, capped
at 32 MiB. A plan accepts at most 512 files and 64 MiB of source input. No engine
or game project is copied by planning or library application.
