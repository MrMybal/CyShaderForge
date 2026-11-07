"""Renderer-backed Unreal scene validation; no Unreal imports or inferred shader coverage.

The deliberately different probe is mandatory. Each camera must observe it, and both repeated
and restored references must agree. Results concern the declared scene images, not all shader outputs.
"""

from pathlib import Path
import copy
import json
import math
import re
import shutil
import struct
import sys
from array import array
import uuid
from .backend import developer_mode
from jsonschema import Draft202012Validator
from .project import confined, digest, write_json
from .history import History, utc
from . import unreal

PHASES = ('baseline', 'repeat', 'candidate', 'probe', 'restored')
WORKLOAD = 'unreal_scene_v1'
UI_PROFILE = {
    'renderer': 'slate_simage_v1',
    'target': 'linear_rgba16f',
    'clear': 'transparent',
    'gamma_correction': False,
    'color_deficiency_correction': False,
    'delta_time': 0,
    'material_time_frozen': False,
}
UI_TIMED_PROFILE = {
    **UI_PROFILE,
    'game_time_frozen': True,
    'real_time_frozen': False,
    'time_source': 'case_time_seconds',
}


def ui_profile(scene):
    result = dict(UI_TIMED_PROFILE if 'time_seconds' in scene['cases'][0] else UI_PROFILE)
    if scene.get('rendering', {}).get('material_only'):
        result.update(material_only=True, target_map_loaded=False)
    return result


def valid_shader_hash(value, engine_version):
    # UE 5.8 replaced the SHA1 shader identity with FShaderHash (xxHash64).
    length = 16 if engine_version.startswith('5.8.') else 40
    return isinstance(value, str) and bool(re.fullmatch('[a-fA-F0-9]{' + str(length) + '}', value))


def assessment_state(value):
    if not value['stable'] or not value['shader_exercised']:
        return 'inconclusive'
    return 'passed' if value['passed'] else 'rejected_outputs'


def load(file):
    file = Path(file).resolve()
    if file.stat().st_size > 8 * 1024**2:
        raise ValueError('Scene manifest exceeds 8 MiB')
    value = json.loads(file.read_text(encoding='utf-8-sig'))
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-scene-v1.schema.json').read_text())
    errors = list(Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise ValueError('Invalid Unreal scene: ' + errors[0].message)
    # JSON permits NaN in Python's default decoder; reject it throughout the contract.
    json.dumps(value, allow_nan=False)
    if len({c['id'] for c in value['cases']}) != len(value['cases']):
        raise ValueError('Duplicate scene case id')
    if sum(c['width'] * c['height'] for c in value['cases']) > 16 * 1024**2:
        raise ValueError('Scene readbacks exceed 16 million pixels per phase')
    names = set()
    packages = set()
    total = 0
    for row in value['assets']:
        key = (row['package'].lower(), row['extension'])
        if row['file'].lower() in names or key in packages:
            raise ValueError('Duplicate scene asset path/package')
        names.add(row['file'].lower())
        packages.add(key)
        path = confined(file.parent, row['file'])
        total += path.stat().st_size
        if total > 1024**3:
            raise ValueError('Scene bundle exceeds 1 GiB')
        if digest(path) != row['sha256']:
            raise ValueError('Scene dependency hash changed: ' + row['file'])
    if value['map'] and (value['map'].lower(), '.umap') not in packages:
        raise ValueError('Scene map is not snapshotted')
    if value['material'] and (value['material'].lower(), '.uasset') not in packages:
        raise ValueError('Target material is not snapshotted')
    for package in value.get('additional_packages', []):
        if not any((package.lower(), extension) in packages for extension in ('.uasset', '.umap')):
            raise ValueError('Additional scene package is not snapshotted')
    missing = [package.lower() for package in value.get('unresolved_soft_packages', [])]
    if len(set(missing)) != len(missing) or any(
        p
        in {value['map'].lower(), value['material'].lower(), *(p.lower() for p in value.get('additional_packages', []))}
        or any(saved == p for saved, _ in packages)
        for p in missing
    ):
        raise ValueError('Unresolved soft package conflicts with required/snapshotted assets')
    identities = [
        (s['shader_type'], s['vertex_factory'], s.get('shader_pipeline', ''), s['permutation_id'])
        for s in value['resident_shaders']
    ]
    if len(set(identities)) != len(identities):
        raise ValueError('Ambiguous resident shader identity')
    if any(not valid_shader_hash(s['output_hash'], value['engine_version']) for s in value['resident_shaders']):
        raise ValueError('Resident shader hash encoding differs from the engine version')
    return value


def snapshot(source, destination):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    scene = load(source)
    if destination.exists():
        raise ValueError('Choose a new scene snapshot directory')
    destination.mkdir(parents=True)
    shutil.copyfile(source, destination / 'scene.json')
    for row in scene['assets']:
        target = confined(destination, row['file'])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(confined(source.parent, row['file']), target)
    load(destination / 'scene.json')
    return destination / 'scene.json'


def export(source, destination):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    saved = snapshot(source, destination)
    index = source.parent / 'material-capture.json'
    exported_index = ''
    if index.exists():
        value = json.loads(index.read_text(encoding='utf-8-sig'))
        if value.get('engine_version') != load(saved)['engine_version']:
            raise ValueError('Scene/job index engine identity differs')
        dumps = value.get('debug_dumps', [])
        if len(dumps) > 4096:
            raise ValueError('Scene index exceeds 4096 observed dumps')
        total = 0
        for row in dumps:
            file = confined(source.parent, row['file'])
            total += file.stat().st_size
            if total > 1024**3 or file.stat().st_size > 64 * 1024**2:
                raise ValueError('Scene debug sources exceed bounded export size')
            target = confined(destination, row['file'])
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError('Scene debug dump collides with an asset/manifest')
            shutil.copyfile(file, target)
        shutil.copyfile(index, destination / 'material-capture.json')
        exported_index = str(destination / 'material-capture.json')
    write_json(
        destination / 'checksums.json',
        {p.relative_to(destination).as_posix(): digest(p) for p in sorted(destination.rglob('*')) if p.is_file()},
    )
    return {'directory': str(destination), 'scene': str(saved), 'index': exported_index}


def resident(scene, selection):
    key = (
        selection['shader_type'],
        selection.get('vertex_factory', ''),
        selection.get('shader_pipeline', ''),
        selection.get('permutation_id', 0),
    )
    rows = [
        r
        for r in scene['resident_shaders']
        if (r['shader_type'], r['vertex_factory'], r.get('shader_pipeline', ''), r['permutation_id']) == key
    ]
    if len(rows) != 1:
        raise ValueError('Selected shader has no unique resident identity in this scene')
    return rows[0]['output_hash']


def inspect(file):
    scene = load(file)
    return {
        'scene': scene,
        'scene_sha256': digest(Path(file)),
        'scope': 'Declared map/cameras or UI material dimensions/tints and resident shader ids; execution coverage requires a different probe in every case',
        'benchmarked': False,
        'cook_enabled': False,
    }


def plan_schema():
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-scene-v1.schema.json').read_text())
    for key in ('kind', 'engine_version', 'assets', 'resident_shaders', 'unresolved_soft_packages'):
        schema['properties'].pop(key)
        if key in schema['required']:
            schema['required'].remove(key)
    schema['properties']['global_shaders'] = {
        'type': 'array',
        'maxItems': 64,
        'items': {
            'type': 'object',
            'additionalProperties': False,
            'required': ['shader_type', 'permutation_id'],
            'properties': {
                'shader_type': {'type': 'string', 'minLength': 1},
                'permutation_id': {'type': 'integer', 'minimum': 0, 'maximum': 65535},
            },
        },
    }
    schema['properties']['shader_selections'] = {
        'type': 'array',
        'maxItems': 64,
        'items': {
            'type': 'object',
            'additionalProperties': False,
            'required': ['shader_type', 'permutation_id'],
            'properties': {
                'shader_type': {'type': 'string', 'minLength': 1},
                'permutation_id': {'type': 'integer', 'minimum': 0, 'maximum': 65535},
                'vertex_factory': {'type': 'string'},
                'shader_pipeline': {'type': 'string'},
            },
        },
    }
    return schema


def capture(
    context, plan, destination, worker, engine, host_project, *, backend='d3d12', adapter=0, feature_level='sm6'
):
    if feature_level not in ('sm5', 'sm6') or (backend == 'd3d12' and feature_level != 'sm6'):
        raise ValueError('Scene capture requires SM6 for D3D12 or SM5/SM6 for Vulkan')
    errors = list(Draft202012Validator(plan_schema()).iter_errors(plan))
    if errors:
        raise ValueError('Invalid scene capture plan: ' + errors[0].message)
    json.dumps(plan, allow_nan=False)
    if len({c['id'] for c in plan['cases']}) != len(plan['cases']):
        raise ValueError('Duplicate scene case id')
    file = context.path('scene-plan.json')
    write_json(file, plan)
    response = worker.run(
        context,
        {
            'action': 'CaptureScene',
            'source': str(file),
            'destination': str(destination),
            'engine': str(engine),
            'host_project': str(host_project),
            'backend': backend,
            'adapter': adapter,
            'feature_level': feature_level,
        },
    )
    if not response.get('ok'):
        raise ValueError(response.get('error', 'Native scene capture failed'))
    load(Path(destination) / 'scene.json')
    return {
        'directory': str(destination),
        'scene': str(Path(destination) / 'scene.json'),
        'index': str(Path(destination) / 'material-capture.json'),
        'metadata': response['result'],
        'log': response['log'],
    }


def _pixels(root, row, case):
    if row['width'] != case['width'] or row['height'] != case['height']:
        raise ValueError('Scene output dimensions changed')
    file = confined(root, row['file'])
    if digest(file) != row['sha256']:
        raise ValueError('Scene readback hash changed')
    data = file.read_bytes()
    size = case['width'] * case['height'] * 4
    if len(data) != size * 4:
        raise ValueError('Scene output has an unexpected byte length')
    values = array('f')
    values.frombytes(data)
    if sys.byteorder != 'little':
        values.byteswap()
    return values


def difference(reference, actual, tolerance):
    failures = nonfinite = 0
    maximum = 0.0
    for a, b in zip(reference, actual, strict=True):
        if not math.isfinite(a) or not math.isfinite(b):
            failures += 1
            nonfinite += 1
        else:
            error = abs(a - b)
            maximum = max(maximum, error)
            failures += error > tolerance['absolute'] + tolerance['relative'] * abs(a)
    return {
        'failed_channels': failures,
        'non_finite_channels': nonfinite,
        'max_absolute_error': None if nonfinite else maximum,
    }


def check(directory, receipt, scene, request_sha):
    directory = Path(directory).resolve()
    if (
        receipt.get('schemaVersion') != 1
        or receipt.get('workload_id') != WORKLOAD
        or receipt.get('request_sha256') != request_sha
        or receipt.get('scene_sha256') != digest(directory / 'scene/scene.json')
        or receipt.get('engine_version') != scene['engine_version']
        or receipt.get('substitution') != 'isolated_editor_inline_code_v1'
        or receipt.get('benchmarked') is not bool(scene.get('timing'))
        or receipt.get('cook_enabled') is not False
    ):
        raise ValueError('Scene receipt identity/scope changed')
    hardware = receipt.get('hardware', {})
    if (
        not all(
            k in hardware
            for k in ('name', 'vendor_id', 'device_id', 'driver_version', 'user_driver_version', 'driver_date')
        )
        or not hardware['name']
    ):
        raise ValueError('Scene receipt has incomplete hardware identity')
    if receipt.get('backend') not in ('D3D12', 'Vulkan'):
        raise ValueError('Scene receipt has unknown RHI')
    if scene.get('rendering', {}).get('capture_source') == 'ui_material':
        profile = ui_profile(scene)
        if receipt.get('rendering') != scene['rendering'] or receipt.get('ui_profile') != profile:
            raise ValueError('UI material render profile changed')
    if scene.get('host_environment'):
        for key in ('project_sha256', 'project_config', 'engine_config', 'plugin_config', 'modules'):
            if receipt.get('host_environment', {}).get(key) != scene['host_environment'].get(key):
                raise ValueError('Scene host configuration/module identity changed')
    outputs = receipt.get('outputs', [])
    expected = {(p, c['id']) for p in PHASES for c in scene['cases']}
    request = json.loads((directory / 'request.json').read_text())
    hashes = {
        p: json.loads((directory / 'inputs' / p / 'compilation.json').read_text(encoding='utf-8-sig'))['output_hash']
        for p in ('baseline', 'candidate', 'probe')
    }
    hashes['repeat'] = hashes['baseline']
    hashes['restored'] = request['resident_output_hash']
    if any(not valid_shader_hash(h, scene['engine_version']) for h in hashes.values()):
        raise ValueError('Invalid compiled scene shader hash')
    if len(outputs) != len(expected) or {(r['phase'], r['id']) for r in outputs} != expected:
        raise ValueError('Incomplete or duplicate scene phase/case coverage')
    if len({r['file'].lower() for r in outputs}) != len(outputs):
        raise ValueError('Scene phase readbacks must use distinct files')
    by_key = {(r['phase'], r['id']): r for r in outputs}
    cases = []
    for row in outputs:
        case = next(c for c in scene['cases'] if c['id'] == row['id'])
        if 'time_seconds' in case and (
            not isinstance(row.get('game_time_seconds'), (int, float))
            or not math.isfinite(row['game_time_seconds'])
            or abs(row['game_time_seconds'] - case['time_seconds']) > 1e-6
        ):
            raise ValueError('UI material game time acknowledgement changed')
        if (
            not isinstance(row.get('rhi_shader_created'), bool)
            or row.get('rhi_shader_hash', '').lower() != hashes[row['phase']].lower()
        ):
            raise ValueError('Scene RHI resource differs from the compiled shader for this phase')
    for case in scene['cases']:
        reference = _pixels(directory, by_key['baseline', case['id']], case)
        compared = {
            p: difference(reference, _pixels(directory, by_key[p, case['id']], case), scene['comparison'])
            for p in PHASES
            if p != 'baseline'
        }
        stable = all(compared[p]['failed_channels'] == 0 for p in ('repeat', 'restored'))
        coverage = (
            compared['probe']['failed_channels'] > 0
            and compared['probe']['non_finite_channels'] == 0
            and all(by_key[p, case['id']]['rhi_shader_created'] for p in PHASES)
        )
        correct = compared['candidate']['failed_channels'] == 0
        cases.append(
            {
                'id': case['id'],
                'width': case['width'],
                'height': case['height'],
                **({k: case[k] for k in ('tint', 'time_seconds') if k in case}),
                'stable': stable,
                'shader_exercised': coverage,
                'passed': stable and coverage and correct,
                'comparisons': compared,
            }
        )
    passed = all(c['passed'] for c in cases)
    benchmark = timing(receipt, scene, hashes) if scene.get('timing') else None
    return {
        'passed': passed,
        'cases': cases,
        'stable': all(c['stable'] for c in cases),
        'shader_exercised': all(c['shader_exercised'] for c in cases),
        **({'benchmark': benchmark} if benchmark else {}),
        'scope': 'Declared scene RGBA outputs only; mandatory shader reachability probe, repeated/restored references; no benchmark or cook authorization',
    }


def timing(receipt, scene, hashes):
    """Recompute paired statistics from raw scene timestamps (never trust a verdict field)."""
    from .validation import stats, paired_result

    plan = scene['timing']
    value = receipt.get('timing') or {}
    if (
        value.get('unit') != 'microseconds'
        or value.get('rounds') != plan['rounds']
        or value.get('samples') != plan['samples']
        or value.get('warmup') != plan['warmup']
        or [c.get('id') for c in value.get('cases', [])] != [c['id'] for c in scene['cases']]
    ):
        raise ValueError('Scene timing receipt differs from the declared timing plan')
    max_cv = plan.get('max_cv', 0.1)
    min_gain = plan.get('min_gain', 0.03)
    cases = {}
    for case in value['cases']:
        rounds = []
        for index, row in enumerate(case.get('rounds', [])):
            if row.get('order') != (['baseline', 'candidate'] if index % 2 == 0 else ['candidate', 'baseline']):
                raise ValueError('Scene timing rounds must alternate baseline/candidate order')
            pair = {}
            for role in ('baseline', 'candidate'):
                samples = row.get(role)
                if (
                    not isinstance(samples, list)
                    or len(samples) != plan['samples']
                    or any(
                        not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0
                        for v in samples
                    )
                ):
                    raise ValueError('Invalid scene GPU timing samples')
                pair[role] = stats([float(v) for v in samples], max_cv)
            rounds.append({'order': row['order'], **pair})
        if len(rounds) != plan['rounds']:
            raise ValueError('Incomplete scene timing rounds')
        cases[case['id']] = paired_result(
            rounds, min_gain, max_cv, binary_identical=hashes['candidate'].lower() == hashes['baseline'].lower()
        )
    return {
        'cases': cases,
        'improved': all(c['improved'] for c in cases.values()),
        'unstable': any(c['unstable'] or not c.get('comparable', True) for c in cases.values()),
        'stable_power_state': value.get('d3d12_stable_power_state'),
        'scope': 'Whole SceneCapture2D GPU time of the declared views on this machine; the shader change is diluted by every other pass. Not a whole-game or packaged-runtime measurement.',
    }


def verify_record(root, capture, node, record):
    directory = Path(record['directory']).resolve()
    if not directory.is_relative_to(root):
        raise ValueError('Scene validation directory escaped experiment')
    for name, sha in record['files'].items():
        if digest(confined(directory, name)) != sha:
            raise ValueError('Scene validation evidence changed')
    if record['state'] == 'error':
        return
    receipt = json.loads((directory / 'scene-readbacks.json').read_text(encoding='utf-8-sig'))
    if receipt != record['receipt']:
        raise ValueError('Stored scene receipt changed')
    scene = load(directory / 'scene/scene.json')
    request = json.loads((directory / 'request.json').read_text())
    if (
        request['context_id'] != capture['context_id']
        or request['candidate']['source_sha256'] != node['source_sha256']
        or request['candidate']['artifact_sha256'] != node['result']['compilation']['artifact_sha256']
        or request['resident_output_hash'] != resident(scene, capture['selection'])
    ):
        raise ValueError('Scene validation source/context changed')
    result = check(directory, receipt, scene, digest(directory / 'request.json'))
    if result != record['assessment'] or record['state'] != assessment_state(result):
        raise ValueError('Scene validation verdict differs from independent verification')


def validate(
    context, root, variant, probe_variant, scene_file, worker, engine, host_project, *, backend='d3d12', adapter=0
):
    root = Path(root).resolve()
    scene_file = Path(scene_file).resolve()
    source_scene = load(scene_file)
    with History(root) as h:
        capture = unreal.verify(h)
        variant = variant or h.setting('selected')
        baseline = h.setting('baseline')
        if probe_variant in (baseline, variant):
            raise ValueError('Scene coverage requires a separate deliberately different probe variant')
        if capture['engine_version'] != source_scene['engine_version']:
            raise ValueError('Scene differs from captured engine build')
        expected = 'vulkan' if 'VULKAN' in capture['selection']['shader_format'] else 'd3d12'
        if backend != expected:
            raise ValueError('Scene backend differs from captured shader format')
        target_hash = resident(source_scene, capture['selection'])
        nodes = {vid: h.get(vid) for vid in (baseline, variant, probe_variant)}
        if nodes[baseline]['result'].get('compilation', {}).get('output_hash', '').lower() != target_hash.lower():
            raise ValueError(
                'Compiled original differs from the resident scene shader; its binding metadata cannot be reused safely'
            )
        for node in nodes.values():
            if (
                node['status'] != 'compiled'
                or node['result']['compilation'].get('artifact_encoding') != 'uncompressed_rhi_shader_code_v1'
            ):
                raise ValueError('Compile original, candidate and probe before scene validation')
            if node['result']['compilation']['bindings'] != nodes[baseline]['result']['compilation']['bindings']:
                raise ValueError('Scene substitution requires identical resource binding ABI')
        if (
            nodes[probe_variant]['result']['compilation']['output_hash']
            == nodes[baseline]['result']['compilation']['output_hash']
        ):
            raise ValueError('Coverage probe compiled to the same code as the original')
        directory = root / 'variants' / variant / ('scene-validation-' + uuid.uuid4().hex[:12])
        record = {
            'id': uuid.uuid4().hex,
            'created': utc(),
            'workload_id': WORKLOAD,
            'directory': str(directory),
            'requested_adapter': adapter,
            'state': 'error',
            'files': {},
            'receipt': None,
            'probe_variant': probe_variant,
            'scene_context': source_scene,
        }
        try:
            saved_scene = snapshot(scene_file, directory / 'scene')
            request = {
                'schemaVersion': 1,
                'context_id': capture['context_id'],
                'scene': str(saved_scene),
                'capture': str(root / 'capture'),
                'resident_output_hash': target_hash,
            }
            for role, vid in (('baseline', baseline), ('candidate', variant), ('probe', probe_variant)):
                node = nodes[vid]
                compiled = node['result']['compilation']
                compile_path = Path(node['result']['artifact']).parent / 'compilation.json'
                if json.loads(compile_path.read_text(encoding='utf-8-sig')) != compiled:
                    raise ValueError('Scene compilation receipt changed')
                folder = directory / 'inputs' / role
                folder.mkdir(parents=True)
                shutil.copyfile(node['result']['artifact'], folder / 'shader.uebin')
                shutil.copyfile(compile_path, folder / 'compilation.json')
                shutil.copyfile(h.source_dir(vid) / 'source.hlsl', folder / 'source.hlsl')
                request[role] = {
                    'artifact': str(folder / 'shader.uebin'),
                    'compilation': str(folder / 'compilation.json'),
                    'source_sha256': node['source_sha256'],
                    'artifact_sha256': compiled['artifact_sha256'],
                    'variant': vid,
                }
            write_json(directory / 'request.json', request)
            native_directory = directory / 'render'
            stable = bool(source_scene.get('timing', {}).get('stable_power_state'))
            if stable and (backend != 'd3d12' or not developer_mode()):
                raise ValueError(
                    'stable_power_state needs D3D12 and Windows developer mode; without it D3D12 removes the device'
                )
            response = worker.run(
                context,
                {
                    'action': 'RenderScene',
                    'engine': str(engine),
                    'host_project': str(host_project),
                    'source': str(directory / 'request.json'),
                    'destination': str(native_directory),
                    'backend': backend,
                    'adapter': adapter,
                    'feature_level': 'sm5' if 'SM5' in capture['selection']['shader_format'] else 'sm6',
                    **({'stable_power_state': True} if stable else {}),
                },
            )
            if not response.get('ok'):
                raise ValueError(response.get('error', 'Unreal scene rendering failed'))
            # Keep native readbacks beside the request, with portable relative paths in the retained receipt.
            receipt = response['result']
            shutil.copyfile(native_directory / 'scene-readbacks.json', directory / 'scene-readbacks.native.json')
            for row in receipt['outputs']:
                row['file'] = 'render/' + row['file']
            write_json(directory / 'scene-readbacks.json', receipt)
            assessment = check(directory, receipt, source_scene, digest(directory / 'request.json'))
            if receipt['backend'] != ('D3D12' if backend == 'd3d12' else 'Vulkan'):
                raise ValueError('Scene worker used another backend')
            record.update(
                state=assessment_state(assessment), receipt=receipt, assessment=assessment, log=response['log']
            )
        except Exception as exc:
            directory.mkdir(parents=True, exist_ok=True)
            write_json(directory / 'scene-error.json', {'error': str(exc), 'type': type(exc).__name__})
            record['error'] = str(exc)
            raise
        finally:
            record['files'] = {
                p.relative_to(directory).as_posix(): digest(p) for p in sorted(directory.rglob('*')) if p.is_file()
            }
            node = h.get(variant)
            h.finish(
                variant,
                node['status'],
                node['reason'],
                {**node['result'], 'host_validations': [*node['result'].get('host_validations', []), record]},
            )
    return {
        'experiment': str(root),
        'variant': variant,
        'passed': record['state'] == 'passed',
        'validation': record,
        'report': unreal.report(root),
    }
