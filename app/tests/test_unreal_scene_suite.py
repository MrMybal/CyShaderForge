"""Synthetic orchestration checks; these tests do not execute Unreal or a GPU."""

import copy
import json
from pathlib import Path
import shutil
import sqlite3
import struct

import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.jobs import RuntimeLock
from cyshaderforge import unreal, unreal_scene, unreal_scene_suite as suite
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from test_runtime import Context
from test_unreal import capture, Compiler
from test_unreal_scene import bundle


class JobContext(Context):
    def progress(self, *args, **kwargs):
        pass


class NativeCompiler(Compiler):
    def run(self, context, request):
        result = super().run(context, request)
        code = Path(request['candidate']).read_text()
        result['compilation'].update(
            artifact_encoding='uncompressed_rhi_shader_code_v1',
            output_hash=('b' if code == 'bad' else 'c' if code == 'probe' else 'a') * 40,
        )
        write_json(Path(request['destination']) / 'compilation.json', result['compilation'])
        return result


class Renderer:
    def __init__(self, fail=None):
        self.calls = 0
        self.fail = fail
        self.driver = 'synthetic'

    def run(self, context, parameters):
        self.calls += 1
        if self.fail:
            raise self.fail
        request_file = Path(parameters['source'])
        request = json.loads(request_file.read_text())
        directory = Path(parameters['destination'])
        directory.mkdir(parents=True)
        scene = unreal_scene.load(request['scene'])
        outputs = []
        for phase in unreal_scene.PHASES:
            role = phase if phase in ('candidate', 'probe') else 'baseline'
            code = (Path(request[role]['artifact']).parent / 'source.hlsl').read_text()
            shader = json.loads(Path(request[role]['compilation']).read_text())['output_hash']
            for case in scene['cases']:
                values = [0.25, 0.5, 0.75, 1.0] * (case['width'] * case['height'])
                if code in ('bad', 'probe'):
                    values[0] += 4
                file = directory / (phase + '-' + case['id'] + '.rgba32f')
                file.write_bytes(struct.pack('<' + 'f' * len(values), *values))
                outputs.append(
                    {
                        'phase': phase,
                        'id': case['id'],
                        'width': case['width'],
                        'height': case['height'],
                        'file': file.name,
                        'sha256': digest(file),
                        'rhi_shader_created': True,
                        'rhi_shader_hash': shader,
                    }
                )
        receipt = {
            'schemaVersion': 1,
            'workload_id': unreal_scene.WORKLOAD,
            'engine_version': scene['engine_version'],
            'scene_sha256': digest(Path(request['scene'])),
            'request_sha256': digest(request_file),
            'outputs': outputs,
            'substitution': 'isolated_editor_inline_code_v1',
            'benchmarked': False,
            'cook_enabled': False,
            'backend': 'D3D12',
            'hardware': {
                'name': 'Synthetic',
                'vendor_id': 1,
                'device_id': 1,
                'driver_version': self.driver,
                'user_driver_version': self.driver,
                'driver_date': 'test',
            },
        }
        write_json(directory / 'scene-readbacks.json', receipt)
        return {'ok': True, 'result': receipt, 'log': 'synthetic'}


def setup(root):
    root.mkdir(parents=True)
    captured = capture(root)
    value = json.loads((captured / 'capture.json').read_text())
    value['selection'].update(
        shader_type='TBasePassPSFNoLightMapPolicy', vertex_factory='FLocalVertexFactory', permutation_id=0
    )
    write_json(captured / 'capture.json', value)
    context = JobContext(root / 'job')
    experiment = root / 'experiment'
    unreal.create(context, captured, experiment)
    compiler = NativeCompiler()
    variants = {
        code: unreal.propose(context, experiment, code, compiler, 'engine', 'host')['variant']
        for code in ('good', 'probe', 'bad')
    }
    bundle(root / 'scene')
    items = [
        {
            'id': code,
            'experiment': str(experiment),
            'scene': str(root / 'scene/scene.json'),
            'variant': variants[code],
            'probe_variant': variants['probe'],
        }
        for code in ('good', 'bad')
    ]
    return context, items


def test_partial_run_export_and_resume_survive_input_cleanup(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    assert (tmp_path / 'inputs').resolve().is_relative_to(tmp_path.resolve())
    shutil.rmtree(tmp_path / 'inputs')
    renderer = Renderer()
    first = suite.run(context, root, renderer, 'engine', 'host', max_items=1)
    assert first['counts'] == {'passed': 1, 'pending': 1} and not first['finished']
    suite.export(root, tmp_path / 'export')
    assert not list((tmp_path / 'export').rglob('*.lock.sqlite3*'))
    result = suite.run(context, tmp_path / 'export', renderer, 'engine', 'host')
    assert result['counts'] == {'passed': 1, 'rejected_outputs': 1} and result['finished']
    assert renderer.calls == 2 and len(result['configurations']) == 1
    assert (
        not (tmp_path / 'export/checksums.json').exists()
        and len(list((tmp_path / 'export/export-receipts').glob('*.json'))) == 1
    )
    suite.run(context, tmp_path / 'export', renderer, 'engine', 'host')
    assert renderer.calls == 2


def test_sdk_scene_suite_records_memory_without_android_request_fields(tmp_path, monkeypatch):
    from cyshaderforge.process_worker import ProcessWorker
    from cyshaderforge.tool import create_runtime
    from test_runtime import wait

    _, items = setup(tmp_path / 'inputs')
    renderer = Renderer()

    def render(worker, context, parameters):
        result = renderer.run(context, parameters)
        result['result'].update(plugin_sha256='a' * 64, conditions='Synthetic scene-suite regression')
        write_json(Path(parameters['destination']) / 'scene-readbacks.json', result['result'])
        return result

    monkeypatch.setattr(ProcessWorker, 'run', render)
    with create_runtime(tmp_path / 'runtime', memory_dir=tmp_path / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Scene suite regression')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(operation, parameters):
            job = wait(runtime, actor, runtime.submit(actor, session, operation, parameters))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        created = call('unreal_scene_suite_create', {'items': items, 'destination': str(tmp_path / 'suite')})
        assert all('request' not in row for row in created['plan']['items'])
        result = call(
            'unreal_scene_suite_run',
            {'suite': created['directory'], 'engine_root': 'synthetic', 'host_project': 'synthetic'},
        )
        assert result['counts'] == {'passed': 1, 'rejected_outputs': 1}
        exported = call('memory_export', {'destination': str(tmp_path / 'dataset')})
        assert exported['manifest']['outcomes'] == {'validated_only': 1, 'rejected_host_validation': 1}


def test_errors_are_retained_and_only_explicitly_retried(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    failed = Renderer(ValueError('controlled failure'))
    result = suite.run(context, root, failed, 'engine', 'host', max_items=1)
    assert result['counts'] == {'error': 1, 'pending': 1}
    renderer = Renderer()
    result = suite.run(context, root, renderer, 'engine', 'host', retry_errors=True)
    assert result['finished'] and renderer.calls == 2
    attempts = result['suite']['items'][0]['attempts']
    assert [r['state'] for r in attempts] == ['error', 'passed']


def test_cancelled_row_can_resume_without_retry_errors(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    with pytest.raises(CyToolError):
        suite.run(context, root, Renderer(CyToolError('Cancelled', 'test cancellation')), 'engine', 'host')
    assert suite.inspect(root)['suite']['items'][0]['attempts'][0]['state'] == 'cancelled'
    assert suite.run(context, root, Renderer(), 'engine', 'host')['finished']


def test_resume_marks_interrupted_attempt_without_erasing_it(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    state = json.loads((root / 'suite.json').read_text())
    item = state['items'][0]
    item.update(state='running', attempts=[{'id': 'interrupted', 'state': 'running', 'started': 'test'}])
    write_json(root / 'suite.json', state)
    result = suite.run(context, root, Renderer(), 'engine', 'host')
    assert [a['state'] for a in result['suite']['items'][0]['attempts']] == ['interrupted', 'passed']


@pytest.mark.parametrize('target', ['plan', 'scene', 'source', 'verdict', 'readback', 'duplicate'])
def test_changed_evidence_or_invented_verdict_is_rejected(tmp_path, target):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    result = suite.create(items, root)
    if target in ('verdict', 'readback', 'duplicate'):
        result = suite.run(context, root, Renderer(), 'engine', 'host')
    row = result['plan']['items'][0]
    if target == 'plan':
        value = json.loads((root / 'plan.json').read_text())
        value['adapter'] = 1
        write_json(root / 'plan.json', value)
    if target == 'scene':
        (root / row['scene']).write_text('{}')
    if target == 'source':
        (root / row['experiment'] / 'variants' / row['variant'] / 'source/source.hlsl').write_text('changed')
    if target in ('verdict', 'duplicate'):
        value = json.loads((root / 'suite.json').read_text())
        item = value['items'][0]
        if target == 'verdict':
            item['state'] = item['attempts'][-1]['state'] = 'rejected_outputs'
        else:
            item['attempts'].append({**item['attempts'][-1], 'id': 'different-id'})
        write_json(root / 'suite.json', value)
    if target == 'readback':
        next((root / row['experiment']).rglob('*.rgba32f')).write_bytes(b'changed')
    with pytest.raises(ValueError):
        suite.inspect(root)


def test_hardware_changes_remain_separate_configurations(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    renderer = Renderer()
    suite.run(context, root, renderer, 'engine', 'host', max_items=1)
    renderer.driver = 'another driver'
    result = suite.run(context, root, renderer, 'engine', 'host')
    assert len(result['configurations']) == 2 and all(len(c['rows']) == 1 for c in result['configurations'])


def test_snapshot_uses_committed_wal_pages(tmp_path):
    _, items = setup(tmp_path / 'inputs')
    original = Path(items[0]['experiment'])
    database = sqlite3.connect(original / 'history.sqlite3')
    database.execute('PRAGMA wal_autocheckpoint=0')
    try:
        database.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', ('wal-canary', json.dumps('committed in WAL')))
        database.commit()
        assert (original / 'history.sqlite3-wal').stat().st_size > 0
        unreal.export(original, tmp_path / 'export')
        with History(tmp_path / 'export/experiment', writable=False) as saved:
            assert saved.setting('wal-canary') == 'committed in WAL'
    finally:
        database.close()


def test_suite_size_limit_preflights_before_creating_output(tmp_path, monkeypatch):
    _, items = setup(tmp_path / 'inputs')
    monkeypatch.setattr(suite, 'MAX_BYTES', 1)
    with pytest.raises(ValueError, match='2 GiB'):
        suite.create(items, tmp_path / 'suite')
    assert not (tmp_path / 'suite').exists()


def test_suite_refuses_simultaneous_run(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    lock = RuntimeLock(root / 'suite.lock.sqlite3')
    try:
        with pytest.raises(CyToolError, match='owned'):
            suite.run(context, root, Renderer(), 'engine', 'host')
    finally:
        lock.close()


def test_suite_export_refuses_a_concurrent_experiment_writer(tmp_path):
    _, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    result = suite.create(items, root)
    experiment = root / result['plan']['items'][0]['experiment']
    with History(experiment):
        with pytest.raises(CyToolError, match='owned'):
            suite.export(root, tmp_path / 'export')
    assert not (tmp_path / 'export').exists()


def test_resume_checks_export_manifest_before_mutation(tmp_path):
    context, items = setup(tmp_path / 'inputs')
    root = tmp_path / 'suite'
    suite.create(items, root)
    suite.export(root, tmp_path / 'export')
    write_json(tmp_path / 'export/checksums.json', {'plan.json': '0' * 64})
    with pytest.raises(ValueError, match='changed before resume'):
        suite.run(context, tmp_path / 'export', Renderer(), 'engine', 'host')
    assert suite.inspect(tmp_path / 'export')['counts'] == {'pending': 2}
