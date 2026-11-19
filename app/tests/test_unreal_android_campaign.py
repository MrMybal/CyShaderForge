"""Synthetic campaign orchestration; no physical GPU or Android connection."""

import json
from pathlib import Path
import shutil

import pytest
from jsonschema import ValidationError
from cyshaderforge.jobs import CyToolError
from cyshaderforge.jobs import RuntimeLock
from cyshaderforge import unreal, unreal_android, unreal_android_campaign as campaign
from cyshaderforge.project import digest, write_json
from cyshaderforge.unreal_android_scene import verify
from test_unreal import capture
from test_unreal_android import scene_fixture
from test_unreal_scene_suite import JobContext, NativeCompiler


def apk_identity(file):
    file = Path(file)
    return {
        'package': 'org.cyshaderforge.test',
        'activity': 'Test',
        'apk_sha256': digest(file),
        'native_lib_sha256': 'e' * 64,
        'bytes': file.stat().st_size,
    }


class Renderer:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail
        self.driver = 'synthetic'
        self.visible = True

    def run(self, context, parameters):
        self.calls.append(Path(parameters['destination']).name)
        if self.fail:
            raise self.fail
        root = Path(parameters['destination'])
        rb = root / 'readbacks'
        rb.mkdir(parents=True)
        request = json.loads((root.parent / 'request.json').read_text())
        raw = scene_fixture(rb)
        raw.update(
            map=request['map'],
            engine_version=request['engine_version'],
            driver_version=self.driver,
            residents=[{'material': request['material'], 'output_hash': request['baseline']['output_hash']}],
        )
        override = parameters.get('_shader_override')
        raw['runtime_override'] = {
            'hooks_compiled': True,
            'requested': bool(override),
            'loaded': bool(override),
            'applied': int(bool(override)),
        }
        if override:
            selected = {k: v for k, v in override.items() if k != 'artifact'}
            write_json(root / 'runtime-override.json', selected)
            raw['runtime_override'].update(selected, request_sha256=digest(root / 'runtime-override.json'))
            code = Path(override['artifact']).read_text()
            if code == 'bad' or (code == 'probe' and self.visible):
                for output in raw['outputs']:
                    file = rb / output['file']
                    pixels = bytearray(file.read_bytes())
                    for index in range(0, len(pixels), 4):
                        pixels[index] += 20
                    file.write_bytes(pixels)
        write_json(rb / 'scene-readbacks.json', raw)
        checked = verify(rb, require_xr=request['xr'])
        checked.update(
            android={'firmware': 'synthetic', 'serial_sha256': 'd' * 64}, apk=apk_identity(parameters['apk'])
        )
        write_json(root / 'android-proof.json', checked)
        return {'ok': True}


def setup(root, monkeypatch):
    monkeypatch.setattr(unreal_android, 'inspect_apk', apk_identity)
    root.mkdir(parents=True)
    captured = capture(root)
    value = json.loads((captured / 'capture.json').read_text())
    value['selection'].update(shader_type='TMobileBasePassPSFNoLightMapPolicy', shader_format='SF_VULKAN_ES31_ANDROID')
    write_json(captured / 'capture.json', value)
    context = JobContext(root / 'job')
    experiment = root / 'experiment'
    unreal.create(context, captured, experiment)
    variants = {
        code: unreal.propose(context, experiment, code, NativeCompiler(), 'engine', 'host')['variant']
        for code in ('good', 'probe', 'bad')
    }
    apk = root / 'fixture.apk'
    apk.write_bytes(b'synthetic package')
    items = [
        {
            'id': code,
            'experiment': str(experiment),
            'variant': variants[code],
            'probe_variant': variants['probe'],
            'apk': str(apk),
            'map': '/Game/Test/Scene',
            'material': '/Game/Test/M.M',
        }
        for code in ('good', 'bad')
    ]
    return context, items


def test_prepare_does_not_start_worker_and_run_is_sequential_portable_resumable(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    created = campaign.create(items, root)
    assert created['counts'] == {'pending': 2} and len(list((root / 'apks').glob('*.apk'))) == 1
    assert (tmp_path / 'inputs').resolve().is_relative_to(tmp_path.resolve())
    shutil.rmtree(tmp_path / 'inputs')
    renderer = Renderer()
    first = campaign.run(context, root, renderer, max_items=1)
    assert first['counts'] == {'passed': 1, 'pending': 1} and not first['finished']
    campaign.export(root, tmp_path / 'export')
    assert not list((tmp_path / 'export').rglob('*.lock.sqlite3*'))
    complete = campaign.run(context, tmp_path / 'export', renderer)
    assert complete['counts'] == {'passed': 1, 'rejected_outputs': 1} and complete['finished']
    assert renderer.calls == ['baseline', 'candidate', 'probe', 'restored'] * 2
    assert len(complete['configurations']) == 1
    assert not (tmp_path / 'export/checksums.json').exists()
    assert len(list((tmp_path / 'export/export-receipts').glob('*.json'))) == 1
    campaign.run(context, tmp_path / 'export', lambda: pytest.fail('Finished rows must not open a device'))
    assert len(renderer.calls) == 8
    campaign.export(tmp_path / 'export', tmp_path / 'completed')
    assert campaign.inspect(tmp_path / 'completed')['finished']


def test_existing_evidence_requires_explicit_validation_id_and_is_labelled(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'first'
    campaign.create(items, root)
    checked = campaign.run(context, root, Renderer())
    rows = []
    for row, item in zip(checked['plan']['items'], checked['campaign']['items']):
        rows.append({k: row[k] for k in items[0]})
        rows[-1].update(
            experiment=str(root / row['experiment']),
            apk=str(root / row['apk']),
            validation_id=item['attempts'][-1]['validation_id'],
        )
    retained = campaign.create(rows, tmp_path / 'retained')
    assert retained['finished'] and all(i['attempts'][0]['origin'] == 'retained' for i in retained['campaign']['items'])
    campaign.run(context, tmp_path / 'retained', lambda: pytest.fail('Retained rows must not open a device'))
    for row in rows:
        row.pop('validation_id')
    fresh = campaign.create(rows, tmp_path / 'fresh')
    assert fresh['counts'] == {'pending': 2} and not fresh['finished']


def test_errors_retained_continue_then_explicit_retry(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    failed = campaign.run(context, root, Renderer(ValueError('controlled failure')), max_items=1)
    assert failed['counts'] == {'error': 1, 'pending': 1}
    renderer = Renderer()
    checked = campaign.run(context, root, renderer)
    assert checked['counts'] == {'error': 1, 'rejected_outputs': 1} and len(renderer.calls) == 4
    checked = campaign.run(context, root, renderer, retry_errors=True)
    assert checked['finished'] and len(renderer.calls) == 8
    assert [a['state'] for a in checked['campaign']['items'][0]['attempts']] == ['error', 'passed']


@pytest.mark.parametrize('code', ['Cancelled', 'Timeout'])
def test_cancel_or_timeout_keeps_attempt_and_stops_campaign(tmp_path, monkeypatch, code):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    with pytest.raises(CyToolError):
        campaign.run(context, root, Renderer(CyToolError(code, 'controlled stop')))
    checked = campaign.inspect(root)
    assert checked['campaign']['items'][0]['attempts'][0]['state'] == ('cancelled' if code == 'Cancelled' else 'error')
    assert checked['campaign']['items'][1]['state'] == 'pending'
    assert campaign.run(context, root, Renderer(), retry_errors=code == 'Timeout')['finished']


def test_interrupted_attempt_preserved(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    state = json.loads((root / 'campaign.json').read_text())
    item = state['items'][0]
    item.update(state='running', attempts=[{'id': 'stopped', 'state': 'running', 'origin': 'run', 'started': 'test'}])
    write_json(root / 'campaign.json', state)
    checked = campaign.run(context, root, Renderer())
    assert [a['state'] for a in checked['campaign']['items'][0]['attempts']] == ['interrupted', 'passed']


@pytest.mark.parametrize('target', ['plan', 'apk', 'source', 'verdict', 'readback', 'duplicate', 'provenance'])
def test_changed_inputs_or_invented_verdict_rejected(tmp_path, monkeypatch, target):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    checked = campaign.create(items, root)
    if target in ('verdict', 'readback', 'duplicate', 'provenance'):
        checked = campaign.run(context, root, Renderer())
    row = checked['plan']['items'][0]
    if target == 'plan':
        plan = json.loads((root / 'plan.json').read_text())
        plan['items'][0]['map'] = '/Game/Other'
        write_json(root / 'plan.json', plan)
    if target == 'apk':
        (root / row['apk']).write_bytes(b'changed package')
    if target == 'source':
        (root / row['experiment'] / 'variants' / row['variant'] / 'source/source.hlsl').write_text('changed')
    if target == 'readback':
        next((root / row['experiment']).rglob('*.bgra8')).write_bytes(bytes(256))
    if target in ('verdict', 'duplicate', 'provenance'):
        state = json.loads((root / 'campaign.json').read_text())
        item = state['items'][0]
        if target == 'verdict':
            item['state'] = item['attempts'][-1]['state'] = 'rejected_outputs'
        elif target == 'duplicate':
            item['attempts'].append({**item['attempts'][-1], 'id': 'another'})
        else:
            item['attempts'][-1].pop('origin')
        write_json(root / 'campaign.json', state)
    with pytest.raises(ValueError):
        campaign.inspect(root)


def test_invisible_probe_inconclusive_and_driver_configs_separate(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    renderer = Renderer()
    campaign.run(context, root, renderer, max_items=1)
    renderer.driver = 'another'
    renderer.visible = False
    checked = campaign.run(context, root, renderer)
    assert checked['counts'] == {'passed': 1, 'inconclusive': 1} and len(checked['configurations']) == 2


@pytest.mark.parametrize('change', ['duplicate', 'probe', 'xr', 'uncompiled', 'unknown', 'global', 'budget'])
def test_invalid_preparation_fails_before_snapshot(tmp_path, monkeypatch, change):
    _, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    if change == 'duplicate':
        items[1]['id'] = items[0]['id']
    if change == 'probe':
        items[0]['probe_variant'] = items[0]['variant']
    if change == 'xr':
        items[0]['xr'] = 1
    if change == 'uncompiled':
        items[0]['variant'] = 'missing'
    if change == 'unknown':
        items[0]['unexpected'] = True
    if change == 'budget':
        monkeypatch.setattr(campaign, 'MAX_BYTES', 1)
    if change == 'global':
        captured = Path(items[0]['experiment']) / 'capture/capture.json'
        data = json.loads(captured.read_text())
        data['selection']['family'] = 'global'
        write_json(captured, data)
    with pytest.raises((ValueError, KeyError, CyToolError, ValidationError)):
        campaign.create(items, root)
    assert not root.exists()


def test_export_checksums_checked_and_busy_lock(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    lock = RuntimeLock(root / 'campaign.lock.sqlite3')
    try:
        with pytest.raises(CyToolError):
            campaign.run(context, root, Renderer())
    finally:
        lock.close()
    campaign.export(root, tmp_path / 'export')
    (tmp_path / 'export/items/good/experiment/capture/source.hlsl').write_text('changed')
    with pytest.raises(ValueError):
        campaign.inspect(tmp_path / 'export')


def test_json_rows_resolve_paths_and_inline_plan(tmp_path):
    from cyshaderforge.project import ROOT

    rows = [
        {
            'id': 'one',
            'experiment': 'experiment',
            'apk': 'fixture.apk',
            'variant': 'candidate',
            'probe_variant': 'probe',
            'map': '/Game/Test/Scene',
            'material': '/Game/Test/M.M',
            'scene_plan_file': str(ROOT / 'examples/unreal/android-post-process-temporal-plan.v1.json'),
        }
    ]
    write_json(tmp_path / 'rows.json', rows)
    loaded = campaign.items_from_file(tmp_path / 'rows.json')
    assert Path(loaded[0]['experiment']).is_absolute() and len(loaded[0]['scene_plan']['cases']) == 8
    assert 'scene_plan_file' not in loaded[0]
    rows[0]['scene_plan'] = {}
    write_json(tmp_path / 'rows.json', rows)
    with pytest.raises(ValueError):
        campaign.items_from_file(tmp_path / 'rows.json')


def test_retained_validation_cannot_be_reused_for_a_changed_request(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    checked = campaign.run(context, root, Renderer(), max_items=1)
    row = checked['plan']['items'][0]
    item = checked['campaign']['items'][0]
    retained = {k: row[k] for k in items[0]}
    retained.update(
        experiment=str(root / row['experiment']),
        apk=str(root / row['apk']),
        validation_id=item['attempts'][-1]['validation_id'],
        map='/Game/Other',
    )
    with pytest.raises(ValueError, match='frozen APK'):
        campaign.create([retained], tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


def test_distinct_apks_retained_per_row_and_configuration(tmp_path, monkeypatch):
    context, items = setup(tmp_path / 'inputs', monkeypatch)
    other = tmp_path / 'second.apk'
    other.write_bytes(b'another synthetic rendering profile')
    items[1]['apk'] = str(other)
    root = tmp_path / 'campaign'
    campaign.create(items, root)
    checked = campaign.run(context, root, Renderer())
    assert checked['finished'] and len(checked['configurations']) == 2
    assert len(list((root / 'apks').glob('*.apk'))) == 2


def test_all_rows_preflight_before_destination_or_worker(tmp_path, monkeypatch):
    _, items = setup(tmp_path / 'inputs', monkeypatch)
    items[1]['probe_variant'] = items[1]['variant']
    with pytest.raises(ValueError, match='separate'):
        campaign.create(items, tmp_path / 'campaign')
    assert not (tmp_path / 'campaign').exists()
