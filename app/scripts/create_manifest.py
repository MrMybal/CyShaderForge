"""Generate the CyShaderForge operation catalogue from the public operation contract."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import sys

sys.path.insert(0, str(ROOT / "app"))
from cyshaderforge.strategies import STRATEGIES

STRATEGY_NAMES = list(STRATEGIES)
text = {"type": "string"}
experiment = {
    "type": "string",
    "minLength": 1,
    "description": "Absolute path to a saved CyShaderForge experiment bundle",
}
gpu = {
    "backend": {
        "enum": ["auto", "d3d12", "vulkan"],
        "default": "auto",
        "description": "auto uses the project or saved experiment backend; adapter indices are backend-specific",
    },
    "adapter": {"type": "integer", "minimum": 0, "default": 0},
    "worker_timeout": {"type": "integer", "minimum": 5, "maximum": 600, "default": 60},
    "debug": {"type": "boolean", "default": False},
}
android = {
    'execution_target': {
        'enum': ['desktop', 'android'],
        'default': 'desktop',
        'description': 'Android uses an ARM64 Vulkan executable over ADB; no fallback to the PC GPU',
    },
    'android_device': {
        'type': 'string',
        'maxLength': 128,
        'default': '',
        'description': 'ADB selector; empty requires exactly one authorized device. Serial is hashed in reports.',
    },
}
gpu.update(android)
contracts = {
    "functions_scan": (
        {
            'sources': {'type': 'array', 'minItems': 1, 'maxItems': 512, 'items': {'type': 'string', 'minLength': 1}},
            'context': {'type': 'object', 'default': {}},
        },
        ['sources'],
        'Index HLSL files, explicit directories, project bundles or verified Unreal captures without compiling or using a GPU. Discover exact/renamed/near functions, call sites and dependency context; incremental persistent index, no source copies or equivalence approval.',
    ),
    "functions_query": (
        {
            'query': {'type': 'string', 'maxLength': 256, 'default': ''},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 20},
            'minimum_similarity': {'type': 'number', 'minimum': 0.8, 'maximum': 1, 'default': 0.85},
        },
        [],
        'Find indexed HLSL functions by name or fingerprint, with occurrences, callers, renamed groups and similar functions. Similarity never grants correctness, performance or replacement permission.',
    ),
    "devices": (
        {"backend": {"enum": ["d3d12", "vulkan"], "default": "d3d12"}},
        [],
        "List actual hardware adapters for D3D12 or Vulkan; no software fallback",
    ),
    "capabilities": (
        {
            'backend': {'enum': ['d3d12', 'vulkan'], 'default': 'd3d12'},
            'adapter': {'type': 'integer', 'minimum': 0, 'default': 0},
        },
        [],
        'Describe shader compilation, execution, validation and benchmark coverage separately, with device features and remaining limitations',
    ),
    "compile": (
        {'project': {'type': 'string', 'minLength': 1}, 'destination': {**text, 'default': ''}, **gpu},
        ['project'],
        'Compile an HLSL stage, raster pipeline or compute sequence to DXIL/SPIR-V. Compilation alone does not validate outputs or measure GPU performance.',
    ),
    "run": (
        {
            "project": {
                "type": "string",
                "minLength": 1,
                "description": "Absolute project.cysf.json path. Declared shader, includes and test data are copied privately as one bundle.",
            },
            "conditions": {"type": "string", "maxLength": 4000, "default": "Unspecified load/power/thermal conditions"},
            **gpu,
        },
        ["project"],
        "Snapshot a project, compile the reference, validate and measure on hardware",
    ),
    "candidate": (
        {
            "experiment": experiment,
            "source": {
                "type": "string",
                "minLength": 1,
                "x-cy-kind": "File",
                "description": "Absolute candidate HLSL path, automatically imported privately",
            },
            "parent": {**text, "default": ""},
            **gpu,
        },
        ["experiment", "source"],
        "Compile, validate and benchmark a candidate against the original; retain every outcome",
    ),
    "optimize": (
        {
            "experiment": experiment,
            "parent": {**text, "default": ""},
            "iterations": {"type": "integer", "minimum": 1, "maximum": 100, "default": 3},
            "strategies": {
                "type": "array",
                "minItems": 1,
                "maxItems": len(STRATEGY_NAMES),
                "items": {"enum": STRATEGY_NAMES},
            },
            "url": {
                **text,
                "default": "",
                "description": "OpenAI-compatible base URL, without credentials. Empty uses CYSF_LLM_URL.",
            },
            "model": {**text, "default": "", "description": "Provider model ID. Empty uses CYSF_LLM_MODEL."},
            "llm_timeout": {"type": "integer", "minimum": 5, "maximum": 600, "default": 120},
            **gpu,
        },
        ["experiment"],
        "Explore constrained transformations with an OpenAI-compatible LLM API",
    ),
    "inspect": (
        {"experiment": experiment},
        ["experiment"],
        "Read graph, acceptance reasons, tested cases, raw statistics and configuration rankings",
    ),
    "prepare": (
        {
            "experiment": experiment,
            "parent": {**text, "default": ""},
            "strategy": {"enum": STRATEGY_NAMES, "default": "loop_unroll"},
        },
        ["experiment"],
        "Return code, includes, hardware, constraints and one transformation for the calling MCP/SDK agent; no built-in model required",
    ),
    "propose": (
        {
            "experiment": experiment,
            "parent": {**text, "default": ""},
            "code": {**text, "minLength": 1, "maxLength": 2097152},
            "provider": {**text, "maxLength": 256, "default": "external-mcp-sdk"},
            "model": {**text, "maxLength": 256, "default": "unspecified"},
            "strategy": {**text, "maxLength": 256, "default": "manual"},
            "changes": {**text, "maxLength": 16000, "default": ""},
            **gpu,
        },
        ["experiment", "code"],
        "Evaluate an agent's complete HLSL source using the same isolated validation and GPU pipeline; retain intermediate nodes and provenance",
    ),
    "select": (
        {"experiment": experiment, "variant": {**text, "minLength": 1}},
        ["experiment", "variant"],
        "Select a validated intermediate or winning node as a branch parent",
    ),
    "export": (
        {
            "experiment": experiment,
            "variant": {**text, "default": ""},
            "destination": {
                **text,
                "default": "",
                "description": "Explicit new directory to export permanently; empty exports in the job",
            },
        },
        ["experiment"],
        "Export source, includes, DXIL/SPIR-V, patch, test bundle and measurement evidence without an AI runtime",
    ),
}
for operation in ('devices', 'capabilities'):
    contracts[operation][0].update(android)
contracts.update(
    {
        'functions_fixture': (
            {
                'source': text,
                'function_id': text,
                'destination': text,
                'rows': {'type': 'integer', 'minimum': 1, 'maximum': 4096, 'default': 1024},
                'seed': {'type': 'integer', 'default': 755031},
                'domains': {'type': 'object', 'default': {}},
            },
            ['source', 'function_id', 'destination'],
            'Generate a batched scalar/vector/matrix numeric function fixture with return/out/inout capture, deterministic domains, finite output checks and exact bit comparisons. Opaque structures, resources and derivatives require explicit fixtures.',
        ),
        'unreal_compile_batch': (
            {
                'source': {'type': 'string', 'minLength': 1},
                'engine_root': {'type': 'string', 'minLength': 1},
                'host_project': {'type': 'string', 'minLength': 1},
                'destination': {**text, 'default': ''},
                'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 1800, 'default': 300},
            },
            ['source', 'engine_root', 'host_project'],
            'Snapshot a bounded original/candidate compilation plan, compile in one native Unreal process and compare resource ABI per job. No GPU validation or gain claim.',
        ),
        'unreal_jobs': (
            {
                'source': {'type': 'string', 'minLength': 1},
                'query': {**text, 'default': ''},
                'family': {**text, 'default': ''},
                'stage': {**text, 'default': ''},
                'shader_type': {**text, 'default': ''},
                'vertex_factory': {**text, 'default': ''},
                'permutation': {'type': 'integer', 'minimum': 0},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500, 'default': 100},
                'offset': {'type': 'integer', 'minimum': 0, 'default': 0},
            },
            ['source'],
            'Inventory native capture indexes and observed debug shader jobs with family, stage, VF and permutation filters, stable IDs, coverage cells and pagination; never execute dump command text.',
        ),
        'unreal_batch_create': (
            {
                'source': {'type': 'string', 'minLength': 1},
                'job_ids': {
                    'type': 'array',
                    'minItems': 1,
                    'maxItems': 64,
                    'uniqueItems': True,
                    'items': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
                },
                'destination': {**text, 'default': ''},
            },
            ['source', 'job_ids'],
            'Snapshot selected observed shader jobs into a restartable compilation batch, without changing their original capture index.',
        ),
        'unreal_batch_run': (
            {
                'batch': {'type': 'string', 'minLength': 1},
                'engine_root': {'type': 'string', 'minLength': 1},
                'host_project': {'type': 'string', 'minLength': 1},
                'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 1800, 'default': 300},
                'max_jobs': {'type': 'integer', 'minimum': 1, 'maximum': 64, 'default': 64},
                'retry_errors': {'type': 'boolean', 'default': False},
            },
            ['batch', 'engine_root', 'host_project'],
            'Capture and compile pending jobs independently with native Unreal; persist each attempt and skip completed jobs on resume. No output or performance claim.',
        ),
        'unreal_batch_inspect': (
            {'batch': {'type': 'string', 'minLength': 1}},
            ['batch'],
            'Inspect saved batch progress, attempts and compiler results, checking source and experiment integrity.',
        ),
        'unreal_batch_export': (
            {'batch': {'type': 'string', 'minLength': 1}, 'destination': {'type': 'string', 'minLength': 1}},
            ['batch', 'destination'],
            'Export a portable batch, snapshots, all attempts and experiment databases before MCP task cleanup.',
        ),
        'unreal_stage': (
            {
                'experiment': experiment,
                'variant': {'type': 'string', 'minLength': 1},
                'destination': {'type': 'string', 'minLength': 1},
            },
            ['experiment', 'variant', 'destination'],
            'Prepare a source override package with exact context and base hashes, installable and cookable directly for testing; optionally attach a passing validation as evidence. Requires the optional engine hook.',
        ),
        'unreal_capture': (
            {
                'kind': {'enum': ['catalog', 'global', 'material', 'debug_dump', 'global_demo', 'material_demo']},
                'engine_root': {'type': 'string', 'minLength': 1},
                'host_project': {'type': 'string', 'minLength': 1},
                'destination': {**text, 'default': ''},
                'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 1800, 'default': 300},
                'backend': {'enum': ['d3d12', 'vulkan'], 'default': 'd3d12'},
                'adapter': {'type': 'integer', 'minimum': 0, 'default': 0},
                'shader_type': text,
                'permutation': {'type': 'integer', 'minimum': 0, 'default': 0},
                'material': text,
                'source': text,
                'shader_format': text,
                'stage': text,
                'entry': text,
                'family': text,
            },
            ['kind', 'engine_root', 'host_project'],
            'Catalog current project shader types, capture a global/material/debug job or run controlled host demos through the Unreal plugin',
        ),
        'unreal_import': (
            {'capture': {'type': 'string', 'minLength': 1}, 'destination': {**text, 'default': ''}},
            ['capture'],
            'Import an immutable Unreal compiler capture, preserving all shader families and native context. Does not imply executable standalone replay.',
        ),
        'unreal_inspect': (
            {'experiment': experiment},
            ['experiment'],
            'Read an Unreal compilation experiment, branches and compiler/ABI rejection reasons',
        ),
        'unreal_prepare': (
            {
                'experiment': experiment,
                'parent': {**text, 'default': ''},
                'strategy': {'enum': STRATEGY_NAMES, 'default': 'redundant_math'},
            },
            ['experiment'],
            'Prepare selected Unreal HLSL and its material/VF/permutation context for the calling agent',
        ),
        'unreal_propose': (
            {
                'experiment': experiment,
                'code': {**text, 'minLength': 1, 'maxLength': 8388608},
                'parent': {**text, 'default': ''},
                'engine_root': {'type': 'string', 'minLength': 1},
                'host_project': {'type': 'string', 'minLength': 1},
                'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 1800, 'default': 300},
                'provider': {**text, 'maxLength': 256, 'default': 'external-mcp-sdk'},
                'changes': {**text, 'maxLength': 16000, 'default': ''},
            },
            ['experiment', 'code', 'engine_root', 'host_project'],
            'Compile a complete Unreal HLSL proposal in an isolated editor process; reject compiler or binding ABI errors. Output equivalence is a separate host validation.',
        ),
        'unreal_export': (
            {'experiment': experiment, 'destination': {'type': 'string', 'minLength': 1}},
            ['experiment', 'destination'],
            'Persist an Unreal experiment before MCP task cleanup, including native context, branches, diagnostics and compiled artifacts',
        ),
    }
)
contracts['unreal_capture'][0]['vertex_factory'] = text
contracts['unreal_capture'][0]['shader_pipeline'] = text
contracts['unreal_prepare'][0]['scene'] = {**text, 'default': ''}
contracts['unreal_stage'][0]['validation_id'] = {
    **text,
    'default': '',
    'description': 'Optional passing scene validation id for this exact native engine-job capture; debug dumps remain ineligible. Staging does not install or qualify a cook.',
}
contracts['unreal_capture'][0]['kind']['enum'].extend(
    [
        'assets',
        'material_target',
        'material_fixture',
        'material_parameters_fixture',
        'material_texture_fixture',
        'material_mips_fixture',
        'material_trilinear_fixture',
        'material_array_fixture',
    ]
)
contracts['unreal_capture'][0]['material_texture_inputs'] = {
    'oneOf': [
        {
            k: v
            for k, v in json.loads((ROOT / ('app/cyshaderforge/schemas/' + name)).read_text()).items()
            if k != '$schema'
        }
        for name in (
            'unreal-material-texture-inputs-v1.schema.json',
            'unreal-material-mip-inputs-v1.schema.json',
            'unreal-material-trilinear-inputs-v1.schema.json',
            'unreal-material-array-inputs-v1.schema.json',
        )
    ]
}
contracts['unreal_capture'][0]['material_inputs'] = {
    k: v
    for k, v in json.loads(
        (ROOT / 'app/cyshaderforge/schemas/unreal-material-inputs-v1.schema.json').read_text(encoding='utf8')
    ).items()
    if k != '$schema'
}
contracts['unreal_capture'][0]['feature_level'] = {
    'enum': ['sm5', 'sm6'],
    'default': 'sm6',
    'description': 'D3D12 uses SM6; Vulkan supports explicit SM5 or SM6. The captured format controls later replay.',
}
selection = json.loads((ROOT / 'app/cyshaderforge/schemas/unreal-selection-v1.schema.json').read_text(encoding='utf8'))[
    'properties'
]['selections']
contracts['unreal_capture_set'] = (
    {
        'selections': selection,
        'destination': {**text, 'default': ''},
        **{k: contracts['unreal_capture'][0][k] for k in ('engine_root', 'host_project', 'worker_timeout')},
    },
    ['selections', 'engine_root', 'host_project'],
    'Capture explicit Global Shader type/permutation/format selections with NullRHI; retain partial native captures and per-selection errors. No GPU validation.',
)
recipe = json.loads((ROOT / 'app/cyshaderforge/schemas/transformation-v1.schema.json').read_text(encoding='utf8'))
recipe = {k: v for k, v in recipe.items() if k not in ('$schema', '$id')}
for operation in ('propose', 'candidate', 'unreal_propose'):
    contracts[operation][0]['transformation'] = recipe
contracts['unreal_propose'][0]['strategy'] = {**text, 'maxLength': 256, 'default': 'manual'}
outcome_names = [
    'measured_gain',
    'no_gain',
    'rejected_validation',
    'rejected_compile',
    'rejected_abi',
    'compile_only',
    'inconclusive',
    'binary_identical',
    'lineage_gain_unattributed',
    'unstable',
    'validated_only',
    'rejected_host_validation',
]
contracts.update(
    {
        'unreal_workloads': (
            {'experiment': {**text, 'default': ''}},
            [],
            'List explicit host workload adapters and their applicability; catalog membership or compilation never implies output validation.',
        ),
        'unreal_validate': (
            {
                'experiment': experiment,
                'variant': {**text, 'default': ''},
                'workload': {
                    'enum': [
                        'auto',
                        'controlled_global_v1',
                        'controlled_runtime_global_v1',
                        'controlled_vertex_v1',
                        'controlled_pixel_v1',
                        'controlled_material_v1',
                    ],
                    'default': 'auto',
                },
                'engine_root': {'type': 'string', 'minLength': 1},
                'host_project': {'type': 'string', 'minLength': 1},
                'backend': {'enum': ['d3d12', 'vulkan'], 'default': 'd3d12'},
                'adapter': {'type': 'integer', 'minimum': 0, 'default': 0},
                'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 1800, 'default': 300},
            },
            ['experiment', 'engine_root', 'host_project'],
            'Execute original and selected compiled artifact on the Unreal RHI using a bounded controlled compute/raster/material workload, independently check readbacks and companion identity, retain per-configuration validation. No benchmark or cook authorization.',
        ),
        'memory_record': (
            {'experiment': experiment, 'variant': {'type': 'string', 'minLength': 1}, 'transformation': recipe},
            ['experiment', 'variant'],
            'Store one saved transformation and its verified evidence. Reimporting copies or identical executable pairs does not increase its score.',
        ),
        'memory_search': (
            {
                'query': {**text, 'default': '', 'maxLength': 4000},
                'strategy': {**text, 'default': ''},
                'context': {
                    'type': 'object',
                    'additionalProperties': False,
                    'properties': {
                        k: text
                        for k in (
                            'mode',
                            'backend',
                            'stage',
                            'family',
                            'engine_version',
                            'configuration_id',
                            'gpu_name',
                        )
                    },
                },
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'default': 5},
            },
            [],
            'Find reusable transformation recipes, preconditions, historical scores per configuration and empirical examples. No automatic application.',
        ),
        'memory_export': (
            {
                'destination': {'type': 'string', 'minLength': 1},
                'outcomes': {'type': 'array', 'minItems': 1, 'uniqueItems': True, 'items': {'enum': outcome_names}},
            },
            ['destination'],
            'Export local evidence JSONL with before/after sources, constraints, raw measurements, labels and grouped train/validation split. No training or upload.',
        ),
    }
)
contracts['unreal_validate'][0]['workload']['enum'].extend(
    [
        'controlled_material_parameters_v1',
        'controlled_material_texture_v1',
        'controlled_material_mips_v1',
        'controlled_material_trilinear_v1',
        'controlled_material_array_v1',
    ]
)
scene_native = {
    k: contracts['unreal_validate'][0][k]
    for k in ('engine_root', 'host_project', 'backend', 'adapter', 'worker_timeout')
}
contracts.update(
    {
        'unreal_override_install': (
            {
                'package': {'type': 'string', 'minLength': 1},
                **{k: scene_native[k] for k in ('engine_root', 'host_project', 'worker_timeout')},
            },
            ['package', 'engine_root', 'host_project'],
            'Preflight actual compiled engine hooks, independently verify scene evidence, install a persistent project-only override manifest with backups and a guarded rollback transaction. No engine mutation or cook claim.',
        ),
        'unreal_override_rollback': (
            {
                'host_project': {'type': 'string', 'minLength': 1},
                'transaction': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'},
            },
            ['host_project', 'transaction'],
            'Restore the preceding project override manifest only if no later edits occurred; preserve installed immutable packages and transaction provenance.',
        ),
        'unreal_scene_fixture': (
            {
                **scene_native,
                'kind': {'enum': ['surface', 'lit', 'post_process', 'post_process_uv'], 'default': 'surface'},
                'destination': {**text, 'default': ''},
            },
            ['engine_root', 'host_project'],
            'Create an ordinary surface, lit or post-process Unreal material in a saved map, optionally with consumed vertex-interpolated UVs; snapshot recursive asset dependencies, resident shader identities and observed compiler jobs.',
        ),
        'unreal_scene_inspect': (
            {'scene': {'type': 'string', 'minLength': 1}},
            ['scene'],
            'Verify a scene bundle and inspect its cameras, assets and exact resident shader identities; no execution claim.',
        ),
        'unreal_scene_export': (
            {'scene': {'type': 'string', 'minLength': 1}, 'destination': {'type': 'string', 'minLength': 1}},
            ['scene', 'destination'],
            'Export scene assets, camera definitions, resident shader ids and observed debug jobs with checksums before MCP session cleanup.',
        ),
        'unreal_scene_capture': (
            {'plan': {'type': 'object'}, 'destination': {**text, 'default': ''}, **scene_native},
            ['plan', 'engine_root', 'host_project'],
            'Snapshot an existing project map, target material, recursive on-disk dependencies, camera or UI-material dimensions/tints and selected resident shaders; capture observed material compiler jobs without saving project assets.',
        ),
        'unreal_scene_validate': (
            {
                'experiment': experiment,
                'variant': {**text, 'default': ''},
                'probe_variant': {'type': 'string', 'minLength': 1},
                'scene': {'type': 'string', 'minLength': 1},
                **scene_native,
            },
            ['experiment', 'probe_variant', 'scene', 'engine_root', 'host_project'],
            'Substitute an ABI-compatible compiled Global/Material/Mesh Material shader in an isolated Unreal editor; render declared cameras or an SImage Slate UI material, compare repeated/restored originals and candidate, require a different coverage probe in every case, and retain readbacks. No benchmark/cook authorization.',
        ),
    }
)
contracts['unreal_cook'] = (
    {
        'maps': {
            'type': 'array',
            'minItems': 1,
            'maxItems': 32,
            'uniqueItems': True,
            'items': {'type': 'string', 'pattern': '^/(Game|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+$'},
        },
        'destination': {**text, 'default': ''},
        'capture_filter': {**text, 'default': '', 'maxLength': 256},
        'required_contexts': {
            'type': 'array',
            'maxItems': 256,
            'uniqueItems': True,
            'items': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
            'default': [],
        },
        **{k: scene_native[k] for k in ('engine_root', 'host_project')},
        'worker_timeout': {'type': 'integer', 'minimum': 10, 'maximum': 7200, 'default': 1800},
    },
    ['maps', 'engine_root', 'host_project'],
    'Cook declared Windows maps in an isolated Unreal process using actual source-engine hooks; retain exact compiler captures, applied-override audit and cooked-file hashes. Missing selected jobs remain unexercised; no packaged runtime equivalence or performance claim.',
)
contracts['unreal_cook'][0]['target_platform'] = {'enum': ['Windows', 'Android_ASTC'], 'default': 'Windows'}
contracts['unreal_runtime_run'] = (
    {
        'game_executable': {'type': 'string', 'minLength': 1},
        'project': {**text, 'default': ''},
        'destination': {**text, 'default': ''},
        'backend': scene_native['backend'],
        'adapter': scene_native['adapter'],
        'worker_timeout': scene_native['worker_timeout'],
        'require_cooked': {'type': 'boolean', 'default': True},
        'expected_output_hash': {**text, 'default': '', 'pattern': '^(?:[a-fA-F0-9]{16}|[a-fA-F0-9]{40})?$'},
    },
    ['game_executable'],
    'Run the opt-in Unreal Runtime Qualification Harness in an isolated game process; verify seven GPU readbacks and guards against an independent integer CPU oracle and optionally require the selected compiler output hash. No general game performance claim.',
)
android_scene_plan = json.loads(
    (ROOT / 'app/cyshaderforge/schemas/unreal-android-scene-plan-v1.schema.json').read_text(encoding='utf8')
)
# Inline local definitions: each operation schema must resolve its references independently.
for key in ('location', 'rotation'):
    android_scene_plan['properties']['cases']['items']['properties'][key] = android_scene_plan['$defs'][key]
android_scene_plan.pop('$defs')
android_scene_plan.pop('$schema')
for operation in ('unreal_scene_fixture', 'unreal_scene_capture'):
    contracts[operation][0]['feature_level'] = {
        'enum': ['sm5', 'sm6'],
        'default': 'sm6',
        'description': 'D3D12 requires SM6; Vulkan can explicitly request SM5 or SM6. Replay infers the level from the captured shader format.',
    }
contracts['unreal_android_run'] = (
    {
        'apk': {'type': 'string', 'minLength': 1},
        'destination': {**text, 'default': ''},
        'scene_plan': android_scene_plan,
        'android_device': android['android_device'],
        'mode': {'enum': ['compute', 'scene'], 'default': 'compute'},
        'map': {
            'type': 'string',
            'pattern': '^/(Game|Engine|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+$',
            'default': '/Game/CysfScene/Scene',
        },
        'xr': {'type': 'boolean', 'default': False},
        'expected_output_hash': {**text, 'default': '', 'pattern': '^(?:[a-fA-F0-9]{16}|[a-fA-F0-9]{40})?$'},
        'worker_timeout': {'type': 'integer', 'minimum': 30, 'maximum': 1800, 'default': 300},
    },
    ['apk'],
    'Install an org.cyshaderforge.* Development qualification APK, verify its installed hash, run bounded cooked Vulkan compute or scene/XR readbacks on Android and independently check the outputs. Does not install into another application or establish a whole-game speedup.',
)
contracts['unreal_android_package'] = (
    {
        **{k: scene_native[k] for k in ('engine_root', 'host_project')},
        'destination': {**text, 'default': ''},
        'maps': contracts['unreal_cook'][0]['maps'],
        'skip_build': {'type': 'boolean', 'default': False},
        'worker_timeout': {'type': 'integer', 'minimum': 30, 'maximum': 7200, 'default': 1800},
    },
    ['engine_root', 'host_project', 'maps'],
    'Build and cook an Android ASTC qualification APK in an isolated cancellable worker; verify embedded cooked data and APK identity. Does not install or qualify runtime results.',
)
contracts['unreal_android_validate'] = (
    {
        'experiment': experiment,
        'variant': {**text, 'default': ''},
        'baseline_apk': {'type': 'string', 'minLength': 1},
        'candidate_apk': {'type': 'string', 'minLength': 1},
        'android_device': android['android_device'],
        'worker_timeout': contracts['unreal_android_run'][0]['worker_timeout'],
    },
    ['experiment', 'baseline_apk', 'candidate_apk'],
    'Validate compiled Runtime Harness Android variants through cooked APKs against the integer CPU oracle. Require exact native shader hashes and matching harness binaries/hardware, persist raw results in the experiment. No automatic cook authorization or performance gain.',
)
contracts['unreal_android_scene_validate'] = (
    {
        'experiment': experiment,
        'variant': {**text, 'default': ''},
        'probe_variant': {'type': 'string', 'minLength': 1},
        'scene_plan': android_scene_plan,
        'apk': {'type': 'string', 'minLength': 1},
        'map': contracts['unreal_android_run'][0]['map'],
        'material': {'type': 'string', 'pattern': '^/[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_/]+\\.[A-Za-z0-9_]+$'},
        'xr': {'type': 'boolean', 'default': False},
        'channel_tolerance': {'type': 'integer', 'minimum': 0, 'maximum': 16, 'default': 1},
        'probe_min_pixels': {'type': 'integer', 'minimum': 1, 'maximum': 4096, 'default': 16},
        'android_device': android['android_device'],
        'worker_timeout': contracts['unreal_android_run'][0]['worker_timeout'],
    },
    ['experiment', 'probe_variant', 'apk', 'map', 'material'],
    'Validate a compiled mobile Material vertex/pixel shader in one cooked qualification APK using the optional runtime RHI library hook. Require a distinct visible probe, matching native identities, repeated/restored references and independent image comparison. No production cook or whole-game gain authorization.',
)
compute_plan = json.loads(
    (ROOT / 'app/cyshaderforge/schemas/unreal-buffer-compute-plan-v1.schema.json').read_text(encoding='utf8')
)
compute_plan.pop('$schema')
texture_plan = json.loads(
    (ROOT / 'app/cyshaderforge/schemas/unreal-texture-compute-plan-v1.schema.json').read_text(encoding='utf8')
)
texture_plan.pop('$schema')
declared_plan = {'oneOf': [compute_plan, texture_plan]}
contracts['unreal_android_run'][0]['mode']['enum'] += ['buffer', 'texture']
contracts['unreal_android_run'][0]['compute_plan'] = declared_plan
contracts['unreal_android_buffer_validate'] = (
    {
        'experiment': experiment,
        'variant': {**text, 'default': ''},
        'apk': {'type': 'string', 'minLength': 1},
        'compute_plan': compute_plan,
        'android_device': android['android_device'],
        'worker_timeout': contracts['unreal_android_run'][0]['worker_timeout'],
    },
    ['experiment', 'apk', 'compute_plan'],
    'Validate a compiled FCysfBufferProbeCS variant using declared uint32 inputs and scalar cases in one cooked APK. Original/candidate/restored trials independently check exact CPU outputs and guards, native override identity and hardware; no performance claim.',
)
contracts['unreal_android_texture_validate'] = (
    {**contracts['unreal_android_buffer_validate'][0], 'compute_plan': texture_plan},
    ['experiment', 'apk', 'compute_plan'],
    'Validate a compiled FCysfTextureProbeCS using declared R32_UINT Texture2D mip chains and scalar cases. One APK, original/candidate/restored, exact CPU outputs and guards, compiled/native/hardware identity; no performance claim.',
)
suite = {'type': 'string', 'minLength': 1}
campaign_items = json.loads(
    (ROOT / 'app/cyshaderforge/schemas/unreal-android-campaign-items-v1.schema.json').read_text(encoding='utf8')
)
campaign_items.pop('$schema')
campaign_items['items']['properties']['scene_plan'] = android_scene_plan
campaign_items['items']['properties']['compute_plan'] = declared_plan
contracts.update(
    {
        'unreal_android_campaign_create': (
            {'items': campaign_items, 'destination': {**text, 'default': ''}},
            ['items'],
            'Prepare a portable Quest campaign from up to sixteen compiled mobile Material vertex/pixel, declared uint32 buffer/texture compute or legacy Global compute rows. Snapshot experiments, APKs and camera/input plans. Optional validation_id explicitly reuses independently verified retained evidence; no device trial or compilation during creation.',
        ),
        'unreal_android_campaign_run': (
            {
                'campaign': suite,
                'android_device': android['android_device'],
                'worker_timeout': contracts['unreal_android_run'][0]['worker_timeout'],
                'max_items': {'type': 'integer', 'minimum': 1, 'maximum': 16, 'default': 16},
                'retry_errors': {'type': 'boolean', 'default': False},
            },
            ['campaign'],
            'Resume pending mixed Quest campaign rows sequentially: Material uses four trials; declared buffer/texture compute uses original/candidate/restored in one APK; legacy compute uses original/candidate APKs. Preserve exact oracles, guards, terminal rows and errors/cancellation, without compilation. Not a performance qualification.',
        ),
        'unreal_android_campaign_inspect': (
            {'campaign': suite},
            ['campaign'],
            'Independently verify frozen APKs, compiled inputs, raw evidence and campaign provenance; group results by actual hardware and rendering configuration.',
        ),
        'unreal_android_campaign_preview': (
            {
                'campaign': suite,
                'max_items': {'type': 'integer', 'minimum': 1, 'maximum': 16, 'default': 16},
                'retry_errors': {'type': 'boolean', 'default': False},
            },
            ['campaign'],
            'Independently verify prepared inputs and preview the exact next row selection, process trials, readbacks and APKs without a device worker, compilation or new evidence. Does not check headset readiness or estimate runtime.',
        ),
        'unreal_android_campaign_export': (
            {'campaign': suite, 'destination': {'type': 'string', 'minLength': 1}},
            ['campaign', 'destination'],
            'Export a resumable Android campaign with APKs, SQLite snapshots, readbacks and file checksums before MCP cleanup.',
        ),
    }
)
contracts.update(
    {
        'unreal_scene_suite_create': (
            {
                'items': {
                    'type': 'array',
                    'minItems': 1,
                    'maxItems': 16,
                    'items': {
                        'type': 'object',
                        'additionalProperties': False,
                        'required': ['id', 'experiment', 'variant', 'probe_variant', 'scene'],
                        'properties': {
                            'id': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,64}$'},
                            **{
                                k: {'type': 'string', 'minLength': 1}
                                for k in ('experiment', 'variant', 'probe_variant', 'scene')
                            },
                        },
                    },
                },
                'destination': {**text, 'default': ''},
                **{k: scene_native[k] for k in ('backend', 'adapter')},
            },
            ['items'],
            'Snapshot up to sixteen explicit compiled variant/scene/probe rows into a persistent Unreal scene validation suite. No shaders are inferred from catalog membership.',
        ),
        'unreal_scene_suite_run': (
            {
                'suite': suite,
                **{k: scene_native[k] for k in ('engine_root', 'host_project', 'worker_timeout')},
                'max_items': {'type': 'integer', 'minimum': 1, 'maximum': 16, 'default': 16},
                'retry_errors': {'type': 'boolean', 'default': False},
            },
            ['suite', 'engine_root', 'host_project'],
            'Resume a scene validation suite in isolated Unreal workers; retain rejection/inconclusive/error attempts, group evidence by actual hardware, and preserve completed rows. No benchmark or cook authorization.',
        ),
        'unreal_scene_suite_inspect': (
            {'suite': suite},
            ['suite'],
            'Independently verify suite snapshots and retained scene verdicts, with counts and observed hardware configurations.',
        ),
        'unreal_scene_suite_export': (
            {'suite': suite, 'destination': {'type': 'string', 'minLength': 1}},
            ['suite', 'destination'],
            'Export a resumable scene suite, its snapshots and GPU readbacks using consistent SQLite backups and file checksums before MCP cleanup.',
        ),
    }
)
manifest = {
    "schemaVersion": 1,
    "protocolVersion": "1.0",
    "id": "cy.shaderforge",
    "name": "CyShaderForge",
    "version": "0.19.0",
    "description": "HLSL experiments on D3D12/Vulkan plus Unreal shader capture and native compilation, controlled through CyMCPSDK",
    "vendor": "Cyberalien",
    "author": "Cyberalien",
    "executable": "runtime/python/Scripts/python.exe app/tool.py",
    "categories": ["development"],
    "tags": ["shader", "gpu", "benchmark"],
    "capabilities": ["jobs", "cancellation", "progress"],
    "backends": [],
    "platforms": [{"os": "Windows", "architecture": "x64", "status": "Experimental", "computeBackends": ["DirectML"]}],
    "interfaces": ["Native", "CLI", "JSONL", "HTTP", "MCP", "ImGui"],
    "runtimeRequirements": [],
    "concurrency": {"policy": "Sequential", "maxWorkers": 1},
    "operations": [],
    "standaloneExecutable": "CyShaderForge.exe",
}
# DirectX 12 is a project backend, not a Core inference engine. Avoid claiming DirectML support.
manifest["platforms"][0]["computeBackends"] = []
report_schema = {
    "type": "object",
    "required": [
        "schemaVersion",
        "configuration_id",
        "environment",
        "project",
        "baseline",
        "selected",
        "variants",
        "rankings",
    ],
    "properties": {
        "schemaVersion": {"const": 1},
        "configuration_id": {"type": "string"},
        "environment": {"type": "object"},
        "project": {"type": "object"},
        "baseline": {"type": ["string", "null"]},
        "selected": {"type": ["string", "null"]},
        "variants": {"type": "array", "items": {"type": "object"}},
        "rankings": {"type": "array", "items": {"type": "object"}},
    },
}
contracts.update(
    {
        'functions_plan': (
            {
                'sources': {
                    'type': 'array',
                    'minItems': 1,
                    'maxItems': 512,
                    'items': {'type': 'string', 'minLength': 1},
                },
                'roots': {'type': 'array', 'maxItems': 32, 'items': text, 'default': []},
            },
            ['sources'],
            'Plan one representative per function group, conservative call reachability, and generated Material input/expression analysis. No GPU required.',
        ),
        'functions_record': (
            {
                'experiment': experiment,
                'variant': text,
                'function_id': text,
                'contract': {
                    'type': 'object',
                    'required': ['input_domain'],
                    'properties': {'input_domain': {'type': 'string', 'minLength': 1}},
                },
            },
            ['experiment', 'variant', 'function_id', 'contract'],
            'Revalidate saved outputs and store a reusable exact function replacement with its explicit input domain and GPU/compiler evidence. Changes outside this function are refused.',
        ),
        'functions_library': (
            {'function_id': {**text, 'default': ''}},
            [],
            'Query reusable function replacements and their scoped evidence; no automatic semantic or performance transfer.',
        ),
        'functions_apply': (
            {'key': text, 'source': text, 'destination': text},
            ['key', 'source', 'destination'],
            'Write a new candidate by replacing exact matching function definitions. Preserve surrounding HLSL; target compilation/validation remains required. Never installs an override.',
        ),
        'spirv_inspect': (
            {
                'artifact': text,
                'encoding': {'enum': ['spv', 'uncompressed_rhi_shader_code_v1'], 'default': 'spv'},
                'reference': {**text, 'default': ''},
                'reference_encoding': {'enum': ['spv', 'uncompressed_rhi_shader_code_v1'], 'default': 'spv'},
            },
            ['artifact'],
            'Inspect or compare SPIR-V size and static instructions, including UE length-prefixed uncompressed Vulkan code. These metrics are not execution-time estimates.',
        ),
    }
)
outputs = {
    'functions_fixture': ({'report': {'type': 'object'}}, ['report']),
    'functions_plan': ({'report': {'type': 'object'}, 'report_file': text}, ['report', 'report_file']),
    'functions_record': (
        {
            'key': text,
            'recorded': {'type': 'boolean'},
            'entry': {'type': 'object'},
            'automatic_promotion': {'const': False},
        },
        ['key', 'recorded', 'entry', 'automatic_promotion'],
    ),
    'functions_library': (
        {'directory': text, 'entries': {'type': 'array'}, 'count': {'type': 'integer'}, 'scope': text},
        ['directory', 'entries', 'count', 'scope'],
    ),
    'functions_apply': (
        {
            'candidate': text,
            'replacements': {'type': 'integer'},
            'key': text,
            'contract': {'type': 'object'},
            'source_sha256': text,
            'candidate_sha256': text,
            'validated': {'const': False},
            'benchmarked': {'const': False},
            'requires_target_validation': {'const': True},
            'installed': {'const': False},
        },
        [
            'candidate',
            'replacements',
            'key',
            'contract',
            'source_sha256',
            'candidate_sha256',
            'validated',
            'benchmarked',
            'requires_target_validation',
            'installed',
        ],
    ),
    'spirv_inspect': ({'report': {'type': 'object'}}, ['report']),
    "functions_scan": (
        {'index': text, 'report': {'type': 'object'}, 'report_file': text},
        ['index', 'report', 'report_file'],
    ),
    "functions_query": (
        {
            'index': text,
            'query': text,
            'groups': {'type': 'array'},
            'scope': text,
            'validated': {'const': False},
            'benchmarked': {'const': False},
        },
        ['index', 'query', 'groups', 'scope', 'validated', 'benchmarked'],
    ),
    "devices": ({"adapters": {"type": "array", "items": {"type": "object"}}}, ["adapters"]),
    "capabilities": ({'capabilities': {'type': 'object'}}, ['capabilities']),
    "compile": (
        {
            'directory': text,
            'artifact': text,
            'format': text,
            'compile_ms': {'type': 'number'},
            'scope': {'const': 'compilation_only'},
            'validated': {'const': False},
            'benchmarked': {'const': False},
        },
        ['directory', 'artifact', 'format', 'compile_ms', 'scope', 'validated', 'benchmarked'],
    ),
    "run": ({"experiment": text, "report": report_schema}, ["experiment", "report"]),
    "candidate": ({"experiment": text, "variant": text, "report": report_schema}, ["experiment", "variant", "report"]),
    "propose": ({"experiment": text, "variant": text, "report": report_schema}, ["experiment", "variant", "report"]),
    "optimize": (
        {"experiment": text, "variants": {"type": "array", "items": text}, "report": report_schema},
        ["experiment", "variants", "report"],
    ),
    "prepare": (
        {
            "parent": text,
            "configuration_id": text,
            "prompt": {
                "type": "object",
                "required": ["source", "dependencies", "hardware", "project", "transformation"],
            },
        },
        ["parent", "configuration_id", "prompt"],
    ),
    "inspect": ({"report": report_schema}, ["report"]),
    "select": ({"selected": text}, ["selected"]),
    "export": ({"directory": text, "report": text}, ["directory", "report"]),
}
unreal_report = {
    'type': 'object',
    'required': ['schemaVersion', 'mode', 'capture', 'baseline', 'variants', 'gain_claim'],
}
batch_output = (
    {
        'directory': text,
        'batch': {'type': 'object'},
        'counts': {'type': 'object'},
        'coverage': {'type': 'object'},
        'finished': {'type': 'boolean'},
    },
    ['directory', 'batch', 'counts', 'finished', 'coverage'],
)
outputs['unreal_compile_batch'] = (
    {'directory': text, 'report': {'type': 'object'}, 'inputs': text},
    ['directory', 'report', 'inputs'],
)
outputs.update({op: batch_output for op in ('unreal_batch_create', 'unreal_batch_run', 'unreal_batch_inspect')})
suite_output = (
    {
        'directory': text,
        'suite': {'type': 'object'},
        'plan': {'type': 'object'},
        'counts': {'type': 'object'},
        'finished': {'type': 'boolean'},
        'configurations': {'type': 'array'},
        'benchmarked': {'const': False},
        'gain_claim': {'type': 'null'},
        'scope': text,
    },
    ['directory', 'suite', 'plan', 'counts', 'finished', 'configurations', 'benchmarked', 'gain_claim', 'scope'],
)
outputs.update(
    {op: suite_output for op in ('unreal_scene_suite_create', 'unreal_scene_suite_run', 'unreal_scene_suite_inspect')}
)
outputs['unreal_scene_suite_export'] = ({'directory': text, 'manifest': text}, ['directory', 'manifest'])
campaign_output = (
    {**suite_output[0], 'campaign': suite_output[0]['suite']},
    [k if k != 'suite' else 'campaign' for k in suite_output[1]],
)
campaign_output[0].pop('suite')
outputs.update(
    {
        op: campaign_output
        for op in ('unreal_android_campaign_create', 'unreal_android_campaign_run', 'unreal_android_campaign_inspect')
    }
)
outputs['unreal_android_campaign_export'] = ({'directory': text, 'manifest': text}, ['directory', 'manifest'])
preview_properties = {
    'schemaVersion': {'const': 1},
    'kind': {'const': 'CyShaderForge.AndroidCampaignPreview'},
    'directory': text,
    'plan_sha256': text,
    'state_sha256': text,
    'max_items': {'type': 'integer'},
    'retry_errors': {'type': 'boolean'},
    'items': {'type': 'array'},
    'selected_ids': {'type': 'array', 'items': text},
    'selected_count': {'type': 'integer'},
    'deferred_count': {'type': 'integer'},
    'processes': {'type': 'integer'},
    'planned_readbacks': {'type': 'integer'},
    'apks': {'type': 'array'},
    'apk_bytes': {'type': 'integer'},
    'requires_xr': {'type': 'boolean'},
    'inputs_verified': {'const': True},
    'device_checked': {'const': False},
    'compilation_required': {'const': False},
    'benchmarked': {'const': False},
    'gain_claim': {'type': 'null'},
    'scope': text,
}
outputs['unreal_android_campaign_preview'] = (preview_properties, list(preview_properties))
outputs.update(
    {
        'unreal_jobs': (
            {
                'index': text,
                'sha256': text,
                'engine_version': text,
                'material': text,
                'jobs': {'type': 'array'},
                'errors': {'type': 'array'},
                'total': {'type': 'integer'},
                'offset': {'type': 'integer'},
                'next_offset': {'type': ['integer', 'null']},
                'scope': text,
                'coverage': {'type': 'object'},
                'capture_completed': {'type': 'boolean'},
            },
            [
                'index',
                'sha256',
                'engine_version',
                'material',
                'jobs',
                'errors',
                'total',
                'offset',
                'next_offset',
                'scope',
                'coverage',
            ],
        ),
        'unreal_batch_export': ({'directory': text, 'manifest': text}, ['directory', 'manifest']),
        'unreal_workloads': (
            {'workloads': {'type': 'array', 'items': {'type': 'object'}}, 'scope': text},
            ['workloads', 'scope'],
        ),
        'unreal_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'unreal_scene_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'unreal_scene_fixture': (
            {'directory': text, 'scene': text, 'index': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'scene', 'index', 'metadata', 'log'],
        ),
        'unreal_scene_capture': (
            {'directory': text, 'scene': text, 'index': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'scene', 'index', 'metadata', 'log'],
        ),
        'unreal_scene_inspect': (
            {
                'scene': {'type': 'object'},
                'scene_sha256': text,
                'scope': text,
                'benchmarked': {'const': False},
                'cook_enabled': {'const': False},
            },
            ['scene', 'scene_sha256', 'scope', 'benchmarked', 'cook_enabled'],
        ),
        'unreal_scene_export': ({'directory': text, 'scene': text, 'index': text}, ['directory', 'scene', 'index']),
        'unreal_override_install': (
            {
                'transaction': text,
                'directory': text,
                'manifest': text,
                'installed': {'const': True},
                'cook_tested': {'const': False},
            },
            ['transaction', 'directory', 'manifest', 'installed', 'cook_tested'],
        ),
        'unreal_override_rollback': (
            {'transaction': text, 'restored': {'const': True}, 'packages_retained': {'const': True}},
            ['transaction', 'restored', 'packages_retained'],
        ),
        'unreal_cook': (
            {'directory': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'metadata', 'log'],
        ),
        'unreal_runtime_run': (
            {'directory': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'metadata', 'log'],
        ),
        'unreal_android_run': (
            {'directory': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'metadata', 'log'],
        ),
        'unreal_android_package': (
            {'directory': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'metadata', 'log'],
        ),
        'unreal_android_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'unreal_android_buffer_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'unreal_android_texture_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'unreal_android_scene_validate': (
            {
                'experiment': text,
                'variant': text,
                'passed': {'type': 'boolean'},
                'validation': {'type': 'object'},
                'report': unreal_report,
            },
            ['experiment', 'variant', 'passed', 'validation', 'report'],
        ),
        'memory_record': (
            {
                'recorded': {'type': 'boolean'},
                'evidence_id': text,
                'outcome': {'enum': outcome_names},
                'pattern': {'type': 'object'},
            },
            ['recorded', 'evidence_id', 'outcome', 'pattern'],
        ),
        'memory_search': (
            {'directory': text, 'matches': {'type': 'array', 'items': {'type': 'object'}}, 'usage': text},
            ['directory', 'matches', 'usage'],
        ),
        'memory_export': (
            {'directory': text, 'dataset': text, 'manifest': {'type': 'object'}},
            ['directory', 'dataset', 'manifest'],
        ),
        'unreal_stage': (
            {
                'directory': text,
                'manifest': text,
                'cook_enabled': {'const': False},
                'cook_eligible': {'type': 'boolean'},
                'cook_tested': {'const': False},
            },
            ['directory', 'manifest', 'cook_enabled', 'cook_eligible', 'cook_tested'],
        ),
        'unreal_capture': (
            {'directory': text, 'metadata': {'type': 'object'}, 'log': text},
            ['directory', 'metadata', 'log'],
        ),
        'unreal_capture_set': (
            {'directory': text, 'index': text, 'metadata': {'type': 'object'}},
            ['directory', 'index', 'metadata'],
        ),
        'unreal_import': ({'experiment': text, 'report': unreal_report}, ['experiment', 'report']),
        'unreal_inspect': ({'report': unreal_report}, ['report']),
        'unreal_prepare': (
            {'parent': text, 'context_id': text, 'prompt': {'type': 'object'}},
            ['parent', 'context_id', 'prompt'],
        ),
        'unreal_propose': (
            {'experiment': text, 'variant': text, 'report': unreal_report},
            ['experiment', 'variant', 'report'],
        ),
        'unreal_export': ({'directory': text, 'report': text}, ['directory', 'report']),
    }
)
contracts['workspace_context'] = (
    {}, [], 'Read the current project and experiment paths from the connected CyShaderForge window.',
)
outputs['workspace_context'] = (
    {'mode': {'enum': ['headless', 'desktop']}, 'project': text, 'experiment': text, 'unreal_experiment': text},
    ['mode'],
)
for id, (properties, required, description) in contracts.items():
    manifest["operations"].append(
        {
            "id": id,
            "name": id,
            "description": description,
            "inputSchema": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
            "outputSchema": {
                "type": "object",
                "properties": outputs[id][0],
                "required": outputs[id][1],
                "additionalProperties": False,
            },
            "resourceRequirements": (
                {"ramBytes": 1073741824, "diskBytes": 805306368}
                if id == "unreal_compile_batch"
                else {} if id == 'workspace_context'
                else {"ramBytes": 268435456, "diskBytes": 134217728}
            ),
            "supportedBackends": [],
            "permissions": [],
            "canRunAsync": True,
            "canCancel": True,
            "supportsProgress": True,
            "exclusiveGroups": ["gpu"]
            if id
            in (
                "run",
                "candidate",
                "propose",
                "optimize",
                "unreal_propose",
                "unreal_capture",
                "unreal_capture_set",
                "unreal_validate",
                "unreal_batch_run",
                "unreal_scene_fixture",
                "unreal_scene_capture",
                "unreal_scene_validate",
                "unreal_scene_suite_run",
                "unreal_cook",
                "unreal_runtime_run",
                "unreal_android_run",
                "unreal_android_package",
                "unreal_android_validate",
                "unreal_android_scene_validate",
                "unreal_android_campaign_run",
                "unreal_android_buffer_validate",
                "unreal_android_texture_validate",
            )
            else [],
        }
    )
(ROOT / "app/cyshaderforge/operations.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
