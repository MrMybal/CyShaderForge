"""Unreal compile experiments. Native context is opaque; compilation never implies output equivalence."""

from pathlib import Path
import hashlib
import json
import re
import shutil
import uuid
import difflib
import sqlite3
from contextlib import closing
from cytools_core.storage import RuntimeLock
from .history import History
from .project import confined, digest, write_json
from jsonschema import Draft202012Validator, ValidationError

PARENTS = {'captured', 'compiled', 'host_validated'}


def attach_material_context(root, context, source_root):
    """Snapshot the fixture asset before importing the immutable capture into an experiment."""
    from .unreal_material_dependencies import snapshot, file_fields

    root = Path(root).resolve()
    capture = load_capture(root)
    context = snapshot(context, source_root, root)
    for row, path, sha in file_fields(context):
        capture['files'][row[path]] = row[sha]
    capture['material_context'] = context
    write_json(root / 'capture.json', capture)
    return load_capture(root)


def load_capture(root):
    root = Path(root).resolve()
    value = json.loads((root / 'capture.json').read_text(encoding='utf-8-sig'))
    if value.get('schemaVersion') != 1 or value.get('producer') != 'CyShaderForge.Unreal':
        raise ValueError('Not an Unreal capture v1')
    if not re.match(r'^5\.[5-8]\.\d+-', value['engine_version']):
        raise ValueError('This bridge targets Unreal 5.5 through 5.8')
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-capture-v1.schema.json').read_text(encoding='utf8'))
    try:
        Draft202012Validator(schema).validate(value)
    except ValidationError as error:
        raise ValueError('Invalid Unreal capture: ' + error.message) from error
    if value.get('codec') != 'FShaderCompileJob.SerializeWorkerInput':
        raise ValueError('Unknown engine context codec')
    files = value['files']
    if not 2 <= len(files) <= 256 or value['source'] not in files or value['context'] not in files:
        raise ValueError('Capture must declare source and compiler context')
    total = 0
    for name, sha in files.items():
        file = confined(root, name)
        if not re.fullmatch(r'[0-9a-f]{64}', sha) or digest(file) != sha:
            raise ValueError(f'Capture hash mismatch: {name}')
        total += file.stat().st_size
    if total > 512 * 1024**2:
        raise ValueError('Unreal capture exceeds 512 MiB')
    if value['context_id'] != files[value['context']] and value.get('identity_codec') not in (
        'cysf-ue-input-v1',
        'cysf-ue-input-v2',
    ):
        raise ValueError('Unknown context identity')
    if not all(isinstance(value['selection'].get(k), str) for k in ('family', 'stage', 'entry', 'shader_format')):
        raise ValueError('Incomplete Unreal shader selection')
    if (
        value.get('material_context')
        and value['files'].get(value['material_context']['asset_file']) != value['material_context']['asset_sha256']
    ):
        raise ValueError('Material context asset is not retained in the capture')
    from .unreal_material_inputs import ASSET, validate

    if value.get('material_context', {}).get('asset_path') == ASSET:
        validate(value['material_context'].get('input_suite'))
    if value.get('material_context'):
        from .unreal_material_dependencies import verify

        verify(root, value['material_context'], value['files'])
        from . import unreal_material_texture as textures

        if value['material_context']['asset_path'] in textures.ASSETS:
            textures.resources(root, value['material_context'])
    return value


def describe_debug_dump(source, origin='', catalog=None):
    """Read official debug comments as data; never execute their command line."""
    text = Path(source).read_text(encoding='utf-8-sig')
    block = re.search(r'/\* DIRECT COMPILE\s*\n(.*?)\nDIRECT COMPILE \*/', text, re.S)
    if not block:
        raise ValueError('Unreal direct-compile metadata missing')
    command = block[1]

    def option(name):
        match = re.search(r'(?<!\S)-' + name + r'=(?:"([^"]*)"|(\S+))', command)
        return (match[1] if match[1] is not None else match[2]) if match else ''

    flags = {
        'vs': 'vertex',
        'ps': 'pixel',
        'gs': 'geometry',
        'cs': 'compute',
        'ms': 'mesh',
        'as': 'amplification',
        'rgs': 'raygeneration',
        'rms': 'miss',
        'rhs': 'hitgroup',
        'rcs': 'callable',
        'wrs': 'workgraph_root',
        'wcs': 'workgraph_compute_node',
    }
    stages = [v for k, v in flags.items() if re.search(r'(?<!\S)-' + k + r'(?=\s|$)', command)]
    if len(stages) != 1 or not option('format') or not option('entry'):
        raise ValueError('Incomplete direct-compile context')
    parts = origin.replace('\\', '/').split('/')
    types = {t['name']: t for t in (catalog or {}).get('shader_types', [])}
    matched = [types[p] for p in parts if p in types]
    selected = matched[-1] if matched else None
    vf = next((p for p in parts if p in (catalog or {}).get('vertex_factories', [])), '')
    permutation = next((int(m[1]) for p in reversed(parts[:-1]) if (m := re.fullmatch(r'(\d+)_[0-9a-f]+', p))), 0)
    result = {
        'source': str(Path(source).resolve()),
        'shader_format': option('format'),
        'stage': stages[0],
        'entry': option('entry'),
        'shader_type': selected['name'] if selected else '',
        'family': selected['family'] if selected else 'other',
        'vertex_factory': vf,
        'permutation': permutation,
    }
    pipeline = next((p for p in parts if p in (catalog or {}).get('pipelines', [])), '')
    if pipeline:
        result['shader_pipeline'] = pipeline
    return result


def verify(history):
    if history.setting('mode') != 'unreal_host':
        raise ValueError('Not an Unreal host experiment')
    root = history.root / 'capture'
    capture = load_capture(root)
    if digest(root / 'capture.json') != history.setting('capture_sha256'):
        raise ValueError('Immutable capture manifest changed')
    for node in history.variants():
        if digest(history.source_dir(node['id']) / 'source.hlsl') != node['source_sha256']:
            raise ValueError('Immutable Unreal variant source changed')
        compilation = node['result'].get('compilation')
        if node['result'].get('compilation_receipt_sha256'):
            if (
                digest(Path(node['result']['artifact']).parent / 'compilation.json')
                != node['result']['compilation_receipt_sha256']
            ):
                raise ValueError('Unreal compilation receipt changed')
        if node['result'].get('patch') and digest(Path(node['result']['patch'])) != node['result']['patch_sha256']:
            raise ValueError('Immutable source patch changed')
        if compilation and compilation.get('compiled'):
            artifact = Path(node['result']['artifact'])
            if digest(artifact) != compilation['artifact_sha256']:
                raise ValueError('Compiled Unreal artifact changed')
        for validation in node['result'].get('host_validations', []):
            from .unreal_validation import verify_record

            verify_record(history.root, capture, node, validation)
        for validation in node['result'].get('android_validations', []):
            from .unreal_android_validation import verify_record as verify_android

            verify_android(history.root, capture, node, validation)
        for validation in node['result'].get('android_buffer_validations', []):
            from .unreal_android_buffer import verify_record as verify_android_buffer

            verify_android_buffer(history.root, capture, node, validation)
        for validation in node['result'].get('android_texture_validations', []):
            from .unreal_android_texture import verify_record as verify_android_texture

            verify_android_texture(history.root, capture, node, validation)
        for validation in node['result'].get('android_scene_validations', []):
            from .unreal_android_material import verify_record as verify_android_material

            verify_android_material(history.root, capture, node, validation)
    return capture


def report(root):
    with History(Path(root), writable=False) as h:
        capture = verify(h)
        return {
            'schemaVersion': 1,
            'mode': 'unreal_host',
            'capture': capture,
            'baseline': h.setting('baseline'),
            'selected': h.setting('selected'),
            'variants': h.variants(),
            'scope': 'Unreal compiler and binding ABI, plus only explicitly retained host workloads; no general scene equivalence',
            'gain_claim': None,
        }


def create(context, capture_root, destination=None):
    capture_root = Path(capture_root).resolve()
    capture = load_capture(capture_root)
    target = Path(destination).resolve() if destination else context.path('unreal-experiment/history.sqlite3').parent
    if target.exists() and any(target.iterdir()):
        raise ValueError('Choose a new Unreal experiment directory')
    for name in ['capture.json', *capture['files']]:
        file = confined(target / 'capture', name)
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(confined(capture_root, name), file)
    with History(target) as h:
        h.set('mode', 'unreal_host')
        h.set('capture_sha256', digest(target / 'capture/capture.json'))
        h.set('capture', capture)
        h.set('origin_root', str(target))
        source = (target / 'capture' / capture['source']).read_text(encoding='utf-8-sig')
        sha = hashlib.sha256(source.encode('utf8')).hexdigest()
        vid = h.add(None, sha, {'provider': 'unreal_capture'})
        folder = h.source_dir(vid)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'source.hlsl').write_text(source, encoding='utf8', newline='')
        h.finish(vid, 'captured', 'Compiler context captured; outputs not yet validated', {})
        h.set('baseline', vid)
        h.set('selected', vid)
    return {'experiment': str(target), 'report': report(target)}


def prepare(root, parent=None, strategy='redundant_math'):
    from .unreal_validation import adapter_for

    with History(Path(root), writable=False) as h:
        capture = verify(h)
        parent = parent or h.setting('selected')
        node = h.get(parent)
        if node['status'] not in PARENTS:
            raise ValueError('Choose a captured, compiled or host-validated parent')
        from . import unreal_material_texture as textures

        resource_inputs = (
            textures.encoded_resources(h.root / 'capture', capture['material_context'])
            if capture.get('material_context', {}).get('asset_path') in textures.ASSETS
            else []
        )
        return {
            'parent': parent,
            'context_id': capture['context_id'],
            'prompt': {
                'source': (h.source_dir(parent) / 'source.hlsl').read_text(encoding='utf8'),
                'selection': capture['selection'],
                'engine_version': capture['engine_version'],
                'compiler_context': capture.get('compiler_context'),
                'material_context': capture.get('material_context'),
                'uniform_buffer_layouts': capture.get('uniform_buffer_layouts', {}),
                'material_resource_inputs': resource_inputs,
                'host_workload': adapter_for(capture),
                'android_buffer_workload': (
                    {
                        'operation': 'unreal_android_buffer_validate',
                        'requires': [
                            'qualification_apk_with_runtime_library_hook',
                            'compiled_candidate',
                            'compute_plan',
                        ],
                        'plan': 'CyShaderForge.UnrealBufferComputePlan v1; 1 through 16 cases with explicit uint32 input arrays and multiplier/addend/xor_mask',
                        'abi': 'Preserve Count, Multiplier, Addend, XorMask, Input SRV, Output UAV, and numthreads(64,1,1)',
                        'oracle': '((Input[i] * multiplier + addend) modulo 2^32) XOR xor_mask; 64 sentinel guard elements',
                        'trials': ['baseline', 'candidate', 'restored'],
                        'benchmarked': False,
                    }
                    if capture['selection'].get('shader_type') == 'FCysfBufferProbeCS'
                    and capture['selection'].get('shader_format') == 'SF_VULKAN_ES31_ANDROID'
                    else None
                ),
                'android_texture_workload': (
                    {
                        'operation': 'unreal_android_texture_validate',
                        'requires': [
                            'qualification_apk_with_runtime_library_hook',
                            'compiled_candidate',
                            'compute_plan',
                        ],
                        'plan': 'CyShaderForge.UnrealTextureComputePlan v1; declared R32_UINT Texture2D complete mip chains and scalar cases',
                        'abi': 'Preserve Width, Height, MipLevel, Multiplier, Addend, XorMask, InputTexture SRV, Output UAV and numthreads(8,8,1)',
                        'oracle': '((Load(x,y,MipLevel) * multiplier + addend) modulo 2^32) XOR xor_mask; 64 sentinel output guards',
                        'trials': ['baseline', 'candidate', 'restored'],
                        'benchmarked': False,
                    }
                    if capture['selection'].get('shader_type') == 'FCysfTextureProbeCS'
                    and capture['selection'].get('shader_format') == 'SF_VULKAN_ES31_ANDROID'
                    else None
                ),
                'android_scene_workload': (
                    {
                        'operation': 'unreal_android_scene_validate',
                        'requires': [
                            'qualification_apk_with_runtime_library_hook',
                            'map',
                            'exact_material_object_path',
                            'compiled_visible_probe',
                        ],
                        'optional_scene_plan': 'CyShaderForge.AndroidScenePlan v1; 1 through 16 named cameras, explicit transforms/FOV/extents; every case must observe the probe',
                        'post_process_profile': (
                            {
                                'requires': 'Explicit scene_plan.rendering.mobile_hdr=true and a matching cooked HDR APK',
                                'controls': 'Preserve PostProcessInput textures, Material/View bindings and fullscreen stage signatures; visible probe and restored references are mandatory',
                            }
                            if capture['selection'].get('shader_type', '').startswith('FPostProcessMaterial')
                            else None
                        ),
                        'scope': 'Declared camera plan, or three legacy default views; no automatic production cook authorization',
                    }
                    if capture['selection'].get('family') in ('material', 'mesh_material')
                    and capture['selection'].get('stage') in ('pixel', 'vertex')
                    and capture['selection'].get('shader_format') == 'SF_VULKAN_ES31_ANDROID'
                    else None
                ),
                'strategy': strategy,
                'constraints': [
                    'Preserve entry points, resource bindings and parameter ABI',
                    'Preserve stage input/output signatures, payload layouts and thread group dimensions; the Unreal CPU submission code is not rewritten',
                    'Preserve shader outputs and precision; do not assume compilation proves equivalence',
                    'Return complete preprocessed HLSL; modify only this selected job',
                ],
                'generated_includes': json.loads(
                    (h.root / 'capture/generated-includes.json').read_text(encoding='utf8')
                ),
                'host_validation_feedback': [
                    {
                        'variant': v['id'],
                        'workload': r['workload_id'],
                        'state': r['state'],
                        'hardware': (r.get('receipt') or {}).get('hardware'),
                        'failed_cases': [
                            c['id']
                            for c in (r.get('assessment') or r.get('receipt') or {}).get('cases', [])
                            if not c['passed']
                        ],
                    }
                    for v in h.variants()
                    for r in v['result'].get('host_validations', [])
                ][-8:],
                'android_validation_feedback': [
                    {
                        'variant': v['id'],
                        'workload': r['workload_id'],
                        'state': r['state'],
                        'hardware': (r.get('receipt') or {}).get('android'),
                        'failed_cases': [
                            c['count'] for c in (r.get('receipt') or {}).get('cases', []) if not c['passed']
                        ],
                    }
                    for v in h.variants()
                    for r in v['result'].get('android_validations', [])
                ][-8:],
                'android_scene_feedback': [
                    {'variant': v['id'], 'state': r['state'], 'assessment': r.get('assessment')}
                    for v in h.variants()
                    for r in v['result'].get('android_scene_validations', [])
                ][-8:],
                'android_buffer_feedback': [
                    {'variant': v['id'], 'state': r['state'], 'assessment': r.get('assessment')}
                    for v in h.variants()
                    for r in v['result'].get('android_buffer_validations', [])
                ][-8:],
                'android_texture_feedback': [
                    {'variant': v['id'], 'state': r['state'], 'assessment': r.get('assessment')}
                    for v in h.variants()
                    for r in v['result'].get('android_texture_validations', [])
                ][-8:],
                'feedback': [
                    {'variant': n['id'], 'status': n['status'], 'reason': n['reason']} for n in h.variants()[-5:]
                ],
            },
        }


def compile_reference(context, root, worker, engine, host_project):
    """Compile the captured original without inventing a transformation node."""
    root = Path(root).resolve()
    with History(root) as h:
        capture = verify(h)
        vid = h.setting('baseline')
        node = h.get(vid)
        if node['status'] == 'compiled':
            return {'experiment': str(root), 'variant': vid, 'compiled': True}
        if node['status'] != 'captured':
            raise ValueError('Reference already has a terminal compilation result')
        directory = root / 'variants' / vid / ('compile-' + uuid.uuid4().hex[:12])
        response = worker.run(
            context,
            {
                'engine': str(engine),
                'host_project': str(host_project),
                'capture': str(root / 'capture'),
                'candidate': str(h.source_dir(vid) / 'source.hlsl'),
                'destination': str(directory),
            },
        )
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Reference compilation failed'))
        receipt = response['compilation']
        if receipt['context_id'] != capture['context_id'] or receipt['candidate_sha256'] != node['source_sha256']:
            raise ValueError('Reference compilation identity mismatch')
        result = {
            'artifact_root': str(root),
            'compilation': receipt,
            'artifact': str(directory / 'shader.uebin'),
            'log': response['log'],
        }
        if (directory / 'compilation.json').is_file():
            result['compilation_receipt_sha256'] = digest(directory / 'compilation.json')
        h.finish(
            vid,
            'compiled' if receipt['compiled'] else 'rejected_compile',
            'Original compilation only; no output validation',
            result,
        )
    return {'experiment': str(root), 'variant': vid, 'compiled': receipt['compiled']}


def propose(context, root, code, worker, engine, host_project, parent=None, metadata=None, *, function_index=None):
    if len(code.encode('utf8')) > 8 * 1024**2:
        raise ValueError('Unreal candidate exceeds 8 MiB')
    root = Path(root).resolve()
    with History(root) as h:
        capture = verify(h)
        parent = parent or h.setting('selected')
        if h.get(parent)['status'] not in PARENTS:
            raise ValueError('Parent is not usable for a proposal')

        def compile_node(vid):
            destination = h.root / 'variants' / vid / ('compile-' + uuid.uuid4().hex[:8])
            discovery = None
            if function_index is not None:
                from .function_index import automatic

                discovery = automatic(
                    function_index,
                    context,
                    h.root / 'variants' / vid / 'functions.json',
                    unreal_root=h.root,
                    parent=vid,
                )
            result = worker.run(
                context,
                {
                    'engine': str(engine),
                    'host_project': str(host_project),
                    'capture': str(h.root / 'capture'),
                    'candidate': str(h.source_dir(vid) / 'source.hlsl'),
                    'destination': str(destination),
                },
            )
            if not result.get('ok'):
                raise ValueError(result.get('error', 'Unreal worker failed'))
            compilation = result['compilation']
            if (
                compilation['context_id'] != capture['context_id']
                or compilation['candidate_sha256'] != h.get(vid)['source_sha256']
            ):
                raise ValueError('Unreal compiler receipt does not match the proposal')
            record = {
                'artifact_root': str(root),
                'compilation': compilation,
                'artifact': str(destination / 'shader.uebin'),
                'log': result['log'],
            }
            if discovery is not None:
                record['function_analysis'] = discovery
            if (destination / 'compilation.json').is_file():
                record['compilation_receipt_sha256'] = digest(destination / 'compilation.json')
            patch = h.root / 'variants' / vid / 'changes.diff'
            if patch.is_file():
                record.update(patch=str(patch), patch_sha256=digest(patch))
            return record

        baseline_id = h.setting('baseline')
        baseline = h.get(baseline_id)
        if baseline['status'] == 'captured':
            baseline_result = compile_node(baseline_id)
            success = baseline_result['compilation']['compiled']
            h.finish(
                baseline_id,
                'compiled' if success else 'rejected_compile',
                'Original compiled with Unreal; outputs unvalidated' if success else 'Original rejected by Unreal',
                baseline_result,
            )
        baseline = h.get(baseline_id)
        if baseline['status'] != 'compiled':
            raise ValueError('Original shader did not compile with this Unreal host')
        vid = h.add(parent, hashlib.sha256(code.encode('utf8')).hexdigest(), metadata or {})
        folder = h.source_dir(vid)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'source.hlsl').write_text(code, encoding='utf8', newline='')
        before = (h.source_dir(parent) / 'source.hlsl').read_text(encoding='utf8')
        patch = ''.join(
            difflib.unified_diff(before.splitlines(True), code.splitlines(True), fromfile=parent, tofile=vid)
        )
        (h.root / 'variants' / vid / 'changes.diff').write_text(patch, encoding='utf8', newline='')
        try:
            result = compile_node(vid)
            compilation = result['compilation']
            if not compilation['compiled']:
                status, reason = 'rejected_compile', 'Unreal rejected the shader; inspect compiler diagnostics'
            elif compilation['bindings'] != baseline['result']['compilation']['bindings']:
                status, reason = 'rejected_abi', 'Resource/parameter binding ABI differs from the original'
            else:
                status, reason = (
                    'compiled',
                    'Unreal compilation and binding ABI passed; outputs still require host validation',
                )
            h.finish(vid, status, reason, result)
        except Exception as error:
            h.finish(vid, 'rejected_error', str(error), {})
            raise
    return {'experiment': str(root), 'variant': vid, 'report': report(root)}


def snapshot(root, destination):
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError('Choose a new export directory outside the experiment')
    # A raw copy of history.sqlite3 can omit committed WAL pages. Hold the same
    # writer lock as History and use SQLite's snapshot API before checking the copy.
    with closing(RuntimeLock(root / 'experiment.lock.sqlite3')), History(root, writable=False) as history:
        verify(history)
        shutil.copytree(
            root, destination, ignore=shutil.ignore_patterns('*.sqlite3-wal', '*.sqlite3-shm', '*.lock.sqlite3*')
        )
        with closing(sqlite3.connect(destination / 'history.sqlite3')) as database:
            history.db.backup(database)
    report(destination)
    return destination


def export(root, destination):
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError('Choose a new export directory outside the experiment')
    snapshot(root, destination / 'experiment')
    value = report(destination / 'experiment')
    write_json(destination / 'report.json', value)
    write_json(
        destination / 'checksums.json',
        {p.relative_to(destination).as_posix(): digest(p) for p in sorted(destination.rglob('*')) if p.is_file()},
    )
    return {'directory': str(destination), 'report': str(destination / 'report.json')}


def stage(root, variant, destination, *, validation_id=None):
    """Prepare an exact-job override. It can be installed and cooked directly; a passing scene or
    controlled validation can optionally be attached as evidence (state host_validated).

    This prepares files only; it never installs an override or claims a successful cook.
    """
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new override package directory')
    with History(root, writable=False) as h:
        capture = verify(h)
        node = h.get(variant)
        if node['status'] != 'compiled':
            raise ValueError('Only an ABI-compatible compiled proposal can be staged')
        if capture.get('capture_origin') == 'unreal_debug_dump':
            raise ValueError(
                'Debug-dump reconstruction cannot identify an automatic cook job; capture through the engine hook'
            )
        if capture.get('identity_codec') not in ('cysf-ue-input-v1', 'cysf-ue-input-v2'):
            raise ValueError('An exact engine job identity is required')
        proof = None
        if validation_id:
            proof = next((r for r in node['result'].get('host_validations', []) if r['id'] == validation_id), None)
            from .unreal_cook_proof import WORKLOADS

            if not proof or proof['workload_id'] not in ('unreal_scene_v1', *WORKLOADS) or proof['state'] != 'passed':
                raise ValueError(
                    'Cook eligibility requires a passing scene or controlled Global validation of this exact variant'
                )
            from .unreal_validation import verify_record

            verify_record(root, capture, node, proof)
        name = f"sources/{capture['context_id']}-{variant}.hlsl"
        target = confined(destination, name)
        target.parent.mkdir(parents=True)
        shutil.copyfile(h.source_dir(variant) / 'source.hlsl', target)
        override = {
            'context_id': capture['context_id'],
            'identity_codec': capture['identity_codec'],
            'engine_version': capture['engine_version'],
            'original_sha256': capture['files'][capture['source']],
            'candidate_sha256': digest(target),
            'source': name,
            'state': 'host_validated' if proof else 'validation_only',
            'variant': variant,
            'selection': capture['selection'],
            'compiler_context': capture.get('compiler_context', {}),
        }
        if proof:
            saved = destination / 'evidence'
            if proof['workload_id'] == 'unreal_scene_v1':
                shutil.copytree(proof['directory'], saved)
                assessment = proof['assessment']
            else:
                from .unreal_cook_proof import retain

                assessment = retain(h, capture, node, proof, saved)
            write_json(saved / 'assessment.json', assessment)
            index = {p.relative_to(saved).as_posix(): digest(p) for p in sorted(saved.rglob('*')) if p.is_file()}
            write_json(saved / 'checksums.json', index)
            override['validation'] = {
                'id': proof['id'],
                'root': 'evidence',
                'checksums_sha256': digest(saved / 'checksums.json'),
                'workload_id': proof['workload_id'],
                'scope': assessment['scope'],
            }
        write_json(destination / 'overrides.json', {'schemaVersion': 1, 'overrides': [override]})
        write_json(
            destination / 'receipt.json',
            {
                'variant': variant,
                'parent': node['parent'],
                'capture_sha256': h.setting('capture_sha256'),
                'outputs_validated': bool(proof),
                'benchmarked': False,
                'requires_engine_hooks': True,
                'cook_enabled': False,
                'cook_eligible': True,
                'cook_tested': False,
                'installed': False,
            },
        )
        write_json(
            destination / 'checksums.json',
            {p.relative_to(destination).as_posix(): digest(p) for p in sorted(destination.rglob('*')) if p.is_file()},
        )
    return {
        'directory': str(destination),
        'manifest': str(destination / 'overrides.json'),
        'cook_enabled': False,
        'cook_eligible': True,
        'cook_tested': False,
    }
