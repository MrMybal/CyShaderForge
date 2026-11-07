"""Persist exact compiled Android Global Shader qualification in the experiment DAG."""

from pathlib import Path
import json
import uuid
from .history import History, utc
from .project import confined, digest, write_json
from .unreal_android import inspect_apk
from .unreal_runtime import verify as verify_readbacks, COUNTS

WORKLOAD = 'unreal_android_runtime_global_v1'


def prepare_request(history, capture, variant, identities):
    """Freeze the controlled compute ABI, oracle and exact compiled/APK pair."""
    selection = capture['selection']
    if (
        selection.get('family') != 'global'
        or selection.get('shader_type') != 'FCysfRuntimeProbeCS'
        or selection.get('stage') != 'compute'
        or selection.get('shader_format') != 'SF_VULKAN_ES31_ANDROID'
    ):
        raise ValueError('This Android workload requires the captured Runtime Qualification Harness Global Shader')
    for key in ('package', 'activity', 'native_lib_sha256'):
        if identities['baseline_apk'][key] != identities['candidate_apk'][key]:
            raise ValueError('Reference and candidate APK harnesses differ')
    baseline = history.setting('baseline')
    variant = variant or history.setting('selected')
    request = {
        'schemaVersion': 1,
        'workload_id': WORKLOAD,
        'context_id': capture['context_id'],
        'engine_version': capture['engine_version'],
        'counts': list(COUNTS),
        'oracle': 'runtime_probe_u32_v1',
        'guard_elements': 64,
        'apks': identities,
    }
    nodes = {}
    from .unreal_scene import valid_shader_hash

    for role, vid in (('baseline', baseline), ('candidate', variant)):
        node = history.get(vid)
        compiled = node['result'].get('compilation', {})
        nodes[role] = node
        if node['status'] not in ('compiled', 'host_validated') or not compiled.get('compiled'):
            raise ValueError('Compile the original and candidate with Unreal before Android validation')
        if not valid_shader_hash(compiled.get('output_hash'), capture['engine_version']):
            raise ValueError('Compiled Android shader has no valid native identity')
        request[role] = {
            'variant': vid,
            'source_sha256': node['source_sha256'],
            **{key: compiled[key] for key in ('output_hash', 'artifact_sha256')},
        }
    if (
        nodes['baseline']['result']['compilation']['bindings']
        != nodes['candidate']['result']['compilation']['bindings']
    ):
        raise ValueError('Android candidate resource ABI differs from the original')
    return request


def _verify_one(root, capture, node, record):
    directory = confined(Path(root), record['directory'])
    if not record.get('files'):
        raise ValueError('Android validation has no retained evidence')
    for name, sha in record['files'].items():
        if digest(confined(directory, name)) != sha:
            raise ValueError('Android validation evidence changed')
    if record['state'] == 'error':
        return
    receipt = json.loads((directory / 'android-proof.json').read_text(encoding='utf8'))
    checked = verify_readbacks(
        directory / 'readbacks', expected_output_hash=node['result']['compilation']['output_hash']
    )
    if checked['engine_version'] != capture['engine_version'] or checked['backend'] != 'Vulkan':
        raise ValueError('Android runtime engine/backend differs from captured compilation')
    if receipt != record['receipt'] or any(receipt.get(k) != v for k, v in checked.items()):
        raise ValueError('Android runtime proof differs from its independently checked readbacks')
    if record['state'] != ('passed' if checked['passed'] else 'rejected_outputs'):
        raise ValueError('Android validation state differs from its readbacks')


def verify_record(root, capture, node, record):
    _verify_one(root, capture, node, record)
    if record['state'] == 'error':
        return
    with History(Path(root), writable=False) as history:
        baseline = history.get(history.setting('baseline'))
        reference_id = record.get('reference_validation_id')
        if reference_id:
            references = [r for r in baseline['result'].get('android_validations', []) if r['id'] == reference_id]
            if len(references) != 1 or references[0]['state'] != 'passed' or reference_id == record['id']:
                raise ValueError('Android candidate has no unique passing original reference')
            reference = references[0]
            _verify_one(root, capture, baseline, reference)
            for key in ('gpu', 'driver_version', 'engine_version', 'android', 'backend'):
                if reference['receipt'].get(key) != record['receipt'].get(key):
                    raise ValueError('Android reference/candidate hardware changed')
            for key in ('package', 'activity', 'native_lib_sha256'):
                if reference['receipt']['apk'].get(key) != record['receipt']['apk'].get(key):
                    raise ValueError('Android reference/candidate APK harnesses changed')
        elif node['id'] != baseline['id']:
            raise ValueError('Android candidate is missing its original reference link')
        if record.get('request_sha256'):
            directory = confined(Path(root), record['directory'])
            file = directory / 'request.json'
            if digest(file) != record['request_sha256'] or 'request.json' not in record['files']:
                raise ValueError('Android compute request changed')
            saved = json.loads(file.read_text(encoding='utf8'))
            role = saved['role']
            request = saved['request']
            if role not in ('baseline', 'candidate') or request != prepare_request(
                history, capture, request['candidate']['variant'], request['apks']
            ):
                raise ValueError('Android compute request differs from its compiled pair')
            if request[role]['variant'] != node['id'] or record['receipt']['apk'] != request['apks'][role + '_apk']:
                raise ValueError('Android compute receipt differs from the requested APK/variant')
            if (role == 'candidate') != bool(reference_id):
                raise ValueError('Android compute reference role changed')
            if role == 'candidate' and reference['receipt']['apk'] != request['apks']['baseline_apk']:
                raise ValueError('Android compute reference APK differs from its request')


def validate(context, root, variant, baseline_apk, candidate_apk, worker):
    from . import unreal

    root = Path(root).resolve()
    baseline_identity = inspect_apk(baseline_apk)
    candidate_identity = inspect_apk(candidate_apk)
    with History(root) as history:
        capture = unreal.verify(history)
        request = prepare_request(
            history, capture, variant, {'baseline_apk': baseline_identity, 'candidate_apk': candidate_identity}
        )
        baseline = request['baseline']['variant']
        variant = request['candidate']['variant']
        context.cancellation.check()
        if callable(worker):
            worker = worker()

        def run(vid, apk, role, reference=None):
            context.cancellation.check()
            node = history.get(vid)
            directory = root / 'variants' / vid / ('android-validation-' + uuid.uuid4().hex[:12])
            record = dict(
                id=uuid.uuid4().hex,
                created=utc(),
                workload_id=WORKLOAD,
                directory=directory.relative_to(root).as_posix(),
                reference_validation_id=reference,
                state='error',
                files={},
                receipt=None,
            )
            try:
                response = worker.run(
                    context,
                    {
                        'apk': str(Path(apk).resolve()),
                        'destination': str(directory),
                        'mode': 'compute',
                        'expected_output_hash': node['result']['compilation']['output_hash'],
                    },
                )
                if not response.get('ok'):
                    raise ValueError(response.get('error', 'Android runtime qualification failed'))
                write_json(directory / 'request.json', {'role': role, 'request': request})
                record['request_sha256'] = digest(directory / 'request.json')
                record.update(
                    receipt=response['result'], state='passed' if response['result']['passed'] else 'rejected_outputs'
                )
                record['files'] = {
                    p.relative_to(directory).as_posix(): digest(p) for p in directory.rglob('*') if p.is_file()
                }
                verify_record(root, capture, node, record)
            except Exception as error:
                directory.mkdir(parents=True, exist_ok=True)
                write_json(directory / 'request.json', {'role': role, 'request': request})
                record['request_sha256'] = digest(directory / 'request.json')
                write_json(directory / 'error.json', {'error': str(error)})
                record.update(
                    state='error',
                    error=str(error),
                    files={p.relative_to(directory).as_posix(): digest(p) for p in directory.rglob('*') if p.is_file()},
                )
                history.finish(
                    vid,
                    node['status'],
                    node['reason'],
                    {**node['result'], 'android_validations': [*node['result'].get('android_validations', []), record]},
                )
                raise
            history.finish(
                vid,
                node['status'],
                node['reason'],
                {**node['result'], 'android_validations': [*node['result'].get('android_validations', []), record]},
            )
            return record

        reference = run(baseline, baseline_apk, 'baseline')
        if reference['state'] != 'passed':
            raise ValueError('Original Android shader failed its CPU oracle')
        candidate = run(variant, candidate_apk, 'candidate', reference['id'])
    return {
        'experiment': str(root),
        'variant': variant,
        'passed': candidate['state'] == 'passed',
        'validation': candidate,
        'report': unreal.report(root),
    }
