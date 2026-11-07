"""Cooked Material contribution checks using one APK and process-local RHI substitution."""

import json
from pathlib import Path
import re
import uuid
from .history import History, utc
from .project import confined, digest, write_json
from .unreal_android_scene import verify

WORKLOAD = 'unreal_android_material_scene_v1'
ROLES = ('baseline', 'candidate', 'probe', 'restored')


def _difference(a, b, tolerance):
    if len(a) != len(b):
        raise ValueError('Scene readback sizes differ')
    failed = sum(abs(x - y) > tolerance for x, y in zip(a, b))
    pixels = sum(any(abs(a[i + j] - b[i + j]) > tolerance for j in range(4)) for i in range(0, len(a), 4))
    return {
        'failed_channels': failed,
        'changed_pixels': pixels,
        'max_absolute_error': max((abs(x - y) for x, y in zip(a, b)), default=0),
    }


def assess(directory, request):
    directory = Path(directory)
    reports = {}
    outputs = {}
    for role in ROLES:
        root = directory / role
        raw = verify(root / 'readbacks', require_xr=request['xr'], expected_plan=request.get('scene_plan'))
        report = json.loads((root / 'android-proof.json').read_text(encoding='utf8'))
        if any(report.get(k) != v for k, v in raw.items()):
            raise ValueError('Android scene proof differs from independently checked readbacks')
        if (
            report['map'] != request['map']
            or report['engine_version'] != request['engine_version']
            or report['apk']['apk_sha256'] != request['apk_sha256']
        ):
            raise ValueError('Scene map, engine or APK differs from the requested experiment')
        if role != 'baseline' and any(
            report.get(k) != reports['baseline'].get(k)
            for k in (
                'android',
                'gpu',
                'driver_version',
                'backend',
                'shader_format',
                'apk',
                'actors',
                'residents',
                'rendering_configuration',
            )
        ):
            raise ValueError('Scene reference/candidate hardware, content or resident shader state changed')
        if not report.get('runtime_override', {}).get('hooks_compiled'):
            raise ValueError('Cooked runtime library hook was not compiled into this APK')
        override = report['runtime_override']
        expected = role in ('candidate', 'probe')
        if override['requested'] != expected:
            raise ValueError('Unexpected runtime shader substitution')
        if expected:
            variant = request[role]
            for key, expected_value in {
                'loaded': True,
                'context_id': request['context_id'],
                'original_output_hash': request['baseline']['output_hash'],
                'output_hash': variant['output_hash'],
                'artifact_sha256': variant['artifact_sha256'],
                'stage': request['stage'],
            }.items():
                if str(override.get(key)).lower() != str(expected_value).lower():
                    raise ValueError('Runtime native shader identity differs from the compiled variant')
            if override['request_sha256'] != digest(root / 'runtime-override.json'):
                raise ValueError('Runtime substitution request changed')
        reports[role] = report
        outputs[role] = {
            (o['phase'], o['view']): confined(root / 'readbacks', o['file']).read_bytes() for o in raw['outputs']
        }
    original = request['baseline']['output_hash'].lower()
    matches = [
        r
        for r in reports['baseline']['residents']
        if r['material'] == request['material'] and r['output_hash'].lower() == original
    ]
    resident = bool(matches)
    stable = (
        all(r['stable'] for r in reports.values()) and reports['baseline']['passed'] and reports['restored']['passed']
    )
    applied = all(reports[r]['runtime_override']['applied'] > 0 for r in ('candidate', 'probe'))
    cases = []
    plan = request.get('scene_plan')
    for view in range(len(plan['cases']) if plan else 3):
        reference = outputs['baseline'][('reference', view)]
        tolerance = request['channel_tolerance']
        repeated = [outputs[r][(phase, view)] for r in ('baseline', 'restored') for phase in ('reference', 'repeat')]
        view_stable = all(_difference(reference, b, tolerance)['failed_channels'] == 0 for b in repeated)
        stable &= view_stable
        candidates = [
            _difference(reference, outputs['candidate'][(phase, view)], tolerance) for phase in ('reference', 'repeat')
        ]
        probes = [
            _difference(reference, outputs['probe'][(phase, view)], tolerance) for phase in ('reference', 'repeat')
        ]
        exercised = applied and resident and all(p['changed_pixels'] >= request['probe_min_pixels'] for p in probes)
        cases.append(
            {
                'id': 'view-' + str(view),
                'view': view,
                'stable': view_stable,
                'shader_exercised': exercised,
                'passed': all(c['failed_channels'] == 0 for c in candidates),
                'candidate': candidates,
                'probe': probes,
            }
        )
        if plan:
            cases[-1].update(
                {
                    k: plan['cases'][view][k]
                    for k in ('id', 'width', 'height', 'temporal_frame_index')
                    if k in plan['cases'][view]
                }
            )
    exercised = all(c['shader_exercised'] for c in cases)
    passed = bool(stable and exercised and reports['candidate']['passed'] and all(c['passed'] for c in cases))
    state = 'inconclusive' if not stable or not exercised else 'passed' if passed else 'rejected_outputs'
    result = {
        'schemaVersion': 1,
        'workload_id': WORKLOAD,
        'passed': passed,
        'state': state,
        'stable': bool(stable),
        'shader_exercised': exercised,
        'resident_hash_matched': resident,
        'cases': cases,
        'hardware': {
            k: reports['baseline'][k] for k in ('gpu', 'driver_version', 'android', 'backend', 'engine_version')
        },
        'benchmarked': False,
        'gain_claim': None,
        'scope': 'Selected cooked Material native content hash, declared map and three cameras, repeated/restored references and visible coverage probe; no production cook authorization or whole-game gain',
    }
    if plan:
        result.update(
            scene_plan=plan,
            scene_context={
                'map': request['map'],
                'material': request['material'],
                'apk_sha256': request['apk_sha256'],
                'scene_plan_sha256': reports['baseline']['scene_plan_sha256'],
            },
            scope='Selected cooked Material native content hash and declared camera plan; repeated/restored references and visible probe in every case; no production cook authorization or whole-game gain',
        )
    if reports['baseline'].get('rendering_configuration'):
        result['rendering_configuration'] = reports['baseline']['rendering_configuration']
        if 'scene_context' in result:
            result['scene_context']['rendering_configuration'] = result['rendering_configuration']
    return result


def verify_record(root, capture, node, record):
    directory = confined(Path(root), record['directory'])
    for name, sha in record['files'].items():
        if digest(confined(directory, name)) != sha:
            raise ValueError('Android Material evidence changed')
    if not record['files']:
        raise ValueError('Missing Android Material evidence')
    if record['state'] == 'error':
        return
    request = json.loads((directory / 'request.json').read_text(encoding='utf8'))
    if (
        request['context_id'] != capture['context_id']
        or request['engine_version'] != capture['engine_version']
        or request['candidate']['source_sha256'] != node['source_sha256']
        or request['candidate']['artifact_sha256'] != node['result']['compilation']['artifact_sha256']
    ):
        raise ValueError('Android Material evidence differs from the compiled source/context')
    with History(Path(root), writable=False) as history:
        for role, current in (
            ('baseline', history.get(history.setting('baseline'))),
            ('candidate', node),
            ('probe', history.get(request['probe']['variant'])),
        ):
            compiled = current['result']['compilation']
            expected = {
                'variant': current['id'],
                'source_sha256': current['source_sha256'],
                **{k: compiled[k] for k in ('output_hash', 'artifact_sha256')},
            }
            if request[role] != expected:
                raise ValueError('Android Material reference or probe compilation identity changed')
    checked = assess(directory, request)
    if checked != record['assessment'] or checked['state'] != record['state']:
        raise ValueError('Android Material assessment changed')


def prepare_request(
    history,
    capture,
    variant,
    probe_variant,
    apk_sha256,
    scene_map,
    material,
    *,
    xr=False,
    channel_tolerance=1,
    probe_min_pixels=16,
    scene_plan=None,
):
    """Preflight compiled mobile inputs without starting a device or a compiler."""
    if type(xr) != bool:
        raise ValueError('XR must be a boolean')
    if not re.fullmatch(r'/[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_/]+', scene_map):
        raise ValueError('Invalid Unreal map package')
    if not re.fullmatch(r'/[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+', material):
        raise ValueError('Choose an exact material object path')
    if (
        type(channel_tolerance) != int
        or not 0 <= channel_tolerance <= 16
        or type(probe_min_pixels) != int
        or not 1 <= probe_min_pixels <= 4096
    ):
        raise ValueError('Invalid scene comparison limits')
    if scene_plan is not None:
        from .unreal_android_scene_plan import validate as validate_plan

        validate_plan(scene_plan)
        if any(probe_min_pixels > c['width'] * c['height'] for c in scene_plan['cases']):
            raise ValueError('Probe pixel threshold exceeds a declared camera extent')
    selection = capture['selection']
    baseline = history.setting('baseline')
    variant = variant or history.setting('selected')
    if probe_variant in (baseline, variant):
        raise ValueError('Choose a separate deliberately different coverage probe')
    if (
        selection['family'] not in ('material', 'mesh_material')
        or selection['stage'] not in ('vertex', 'pixel')
        or selection['shader_format'] != 'SF_VULKAN_ES31_ANDROID'
    ):
        raise ValueError('Cooked Android Material validation requires a mobile Material vertex/pixel compiler capture')
    if selection.get('shader_type', '').startswith('FPostProcessMaterial') and not (
        scene_plan and scene_plan.get('rendering', {}).get('mobile_hdr') is True
    ):
        raise ValueError(
            'Mobile post-process validation requires an explicit camera plan with rendering.mobile_hdr=true and a matching cooked HDR APK'
        )
    nodes = {
        role: history.get(vid)
        for role, vid in (('baseline', baseline), ('candidate', variant), ('probe', probe_variant))
    }
    for node in nodes.values():
        compiled = node['result'].get('compilation', {})
        if (
            node['status'] not in ('compiled', 'host_validated')
            or not compiled.get('compiled')
            or compiled.get('artifact_encoding') != 'uncompressed_rhi_shader_code_v1'
        ):
            raise ValueError('Compile the original, candidate and coverage probe before Android scene validation')
        if compiled['bindings'] != nodes['baseline']['result']['compilation']['bindings']:
            raise ValueError('Material variant resource ABI differs from the original')
    if (
        nodes['probe']['result']['compilation']['output_hash']
        == nodes['baseline']['result']['compilation']['output_hash']
    ):
        raise ValueError('The coverage probe must compile to a different native shader')
    request = {
        'schemaVersion': 1,
        'context_id': capture['context_id'],
        'engine_version': capture['engine_version'],
        'stage': selection['stage'],
        'map': scene_map,
        'material': material,
        'apk_sha256': apk_sha256,
        'xr': xr,
        'channel_tolerance': channel_tolerance,
        'probe_min_pixels': probe_min_pixels,
    }
    if scene_plan is not None:
        request['scene_plan'] = scene_plan
    for role, node in nodes.items():
        request[role] = {
            'variant': node['id'],
            'source_sha256': node['source_sha256'],
            **{k: node['result']['compilation'][k] for k in ('output_hash', 'artifact_sha256')},
        }
    return request


def validate(
    context,
    root,
    variant,
    probe_variant,
    apk,
    scene_map,
    material,
    worker,
    *,
    xr=False,
    channel_tolerance=1,
    probe_min_pixels=16,
    scene_plan=None,
):
    from . import unreal
    from .unreal_android import inspect_apk

    root = Path(root).resolve()
    identity = inspect_apk(apk)
    with History(root) as history:
        capture = unreal.verify(history)
        selection = capture['selection']
        baseline = history.setting('baseline')
        variant = variant or history.setting('selected')
        request = prepare_request(
            history,
            capture,
            variant,
            probe_variant,
            identity['apk_sha256'],
            scene_map,
            material,
            xr=xr,
            channel_tolerance=channel_tolerance,
            probe_min_pixels=probe_min_pixels,
            scene_plan=scene_plan,
        )
        nodes = {role: history.get(request[role]['variant']) for role in ('baseline', 'candidate', 'probe')}
        directory = root / 'variants' / variant / ('android-scene-' + uuid.uuid4().hex[:12])
        directory.mkdir(parents=True)
        write_json(directory / 'request.json', request)
        record = {
            'id': uuid.uuid4().hex,
            'created': utc(),
            'workload_id': WORKLOAD,
            'directory': directory.relative_to(root).as_posix(),
            'state': 'error',
            'files': {},
            'assessment': None,
        }
        try:
            if callable(worker):
                worker = worker()
            for role in ROLES:
                context.cancellation.check()
                parameters = {
                    'apk': str(Path(apk).resolve()),
                    'destination': str(directory / role),
                    'mode': 'scene',
                    'map': scene_map,
                    'xr': xr,
                }
                if scene_plan is not None:
                    parameters['scene_plan'] = scene_plan
                if role in ('candidate', 'probe'):
                    node = nodes[role]
                    parameters['_shader_override'] = {
                        'schemaVersion': 1,
                        'engine_version': capture['engine_version'],
                        'context_id': capture['context_id'],
                        'original_output_hash': request['baseline']['output_hash'],
                        'stage': selection['stage'],
                        'artifact': node['result']['artifact'],
                        **{k: node['result']['compilation'][k] for k in ('artifact_sha256', 'output_hash')},
                    }
                context.log('Cooked Android Material: ' + role)
                response = worker.run(context, parameters)
                if not response.get('ok'):
                    raise ValueError(response.get('error', 'Android scene trial failed'))
            assessment = assess(directory, request)
            write_json(directory / 'assessment.json', assessment)
            record.update(state=assessment['state'], assessment=assessment)
        except Exception as error:
            record['error'] = str(error)
            write_json(directory / 'error.json', {'error': str(error)})
            raise
        finally:
            record['files'] = {
                p.relative_to(directory).as_posix(): digest(p) for p in directory.rglob('*') if p.is_file()
            }
            node = history.get(variant)
            history.finish(
                variant,
                node['status'],
                node['reason'],
                {
                    **node['result'],
                    'android_scene_validations': [*node['result'].get('android_scene_validations', []), record],
                },
            )
    return {
        'experiment': str(root),
        'variant': variant,
        'passed': assessment['passed'],
        'validation': record,
        'report': unreal.report(root),
    }
