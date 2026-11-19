"""Synthetic mixed compute/Material campaigns; no physical Android trials."""

import copy
import json
from pathlib import Path
import shutil

import pytest
from jsonschema import ValidationError
from cyshaderforge.jobs import CyToolError
from cyshaderforge import unreal, unreal_android_validation as compute, unreal_android_campaign as campaign
from cyshaderforge.history import History
from cyshaderforge.project import write_json, digest
from cyshaderforge.unreal_runtime import COUNTS, verify
from test_unreal import capture
from test_unreal_runtime import receipt
from test_unreal_scene_suite import JobContext, NativeCompiler
from test_unreal_android_campaign import setup as material_setup, Renderer as MaterialRenderer, apk_identity


def setup(root, monkeypatch, selection=None):
    from cyshaderforge import unreal_android

    monkeypatch.setattr(unreal_android, 'inspect_apk', apk_identity)
    monkeypatch.setattr(compute, 'inspect_apk', apk_identity)
    root.mkdir(parents=True)
    cap = capture(root, 'global', 'compute')
    value = unreal.load_capture(cap)
    value['selection'].update(shader_type='FCysfRuntimeProbeCS', shader_format='SF_VULKAN_ES31_ANDROID', entry='MainCS')
    value['selection'].update(selection or {})
    write_json(cap / 'capture.json', value)
    context = JobContext(root / 'job')
    experiment = root / 'experiment'
    unreal.create(context, cap, experiment)
    variants = {
        code: unreal.propose(context, experiment, code, NativeCompiler(), 'engine', 'host')['variant']
        for code in ('good', 'bad')
    }
    apks = {}
    for role in ('original', 'good', 'bad'):
        file = root / (role + '.apk')
        file.write_text('compute-' + role)
        apks[role] = str(file)
    rows = [
        {
            'id': 'compute-' + code,
            'kind': 'global_compute',
            'experiment': str(experiment),
            'variant': variants[code],
            'baseline_apk': apks['original'],
            'candidate_apk': apks[code],
        }
        for code in ('good', 'bad')
    ]
    return context, rows, value['engine_version']


class Renderer:
    def __init__(self, engine):
        self.engine = engine
        self.calls = []
        self.driver = 'synthetic'
        self.fail = None
        self.material = MaterialRenderer()
        self.applied_identity = None
        self.reference_bad = False

    def run(self, context, parameters):
        if parameters['mode'] == 'scene':
            self.calls.append('material-' + Path(parameters['destination']).name)
            return self.material.run(context, parameters)
        role = Path(parameters['apk']).read_text()
        self.calls.append(role)
        if self.fail:
            raise self.fail
        root = Path(parameters['destination'])
        rb = root / 'readbacks'
        rb.mkdir(parents=True)
        raw = receipt(rb)
        raw.update(
            backend='Vulkan',
            engine_version=self.engine,
            driver_version=self.driver,
            output_hash=parameters['expected_output_hash'],
        )
        if role == 'compute-bad' or (self.reference_bad and role == 'compute-original'):
            case = next(c for c in raw['cases'] if c['count'] == 65)
            case['passed'] = False
            raw['passed'] = False
            file = rb / case['file']
            values = bytearray(file.read_bytes())
            values[0] ^= 1
            file.write_bytes(values)
        write_json(rb / 'runtime.json', raw)
        checked = verify(rb, expected_output_hash=parameters['expected_output_hash'])
        checked.update(
            android={'firmware': 'synthetic', 'serial_sha256': 'd' * 64},
            apk=self.applied_identity or apk_identity(parameters['apk']),
        )
        write_json(root / 'android-proof.json', checked)
        return {'ok': True, 'result': checked}


def test_mixed_campaign_runs_in_order_without_compiler_and_survives_input_cleanup(tmp_path, monkeypatch):
    context, compute_rows, engine = setup(tmp_path / 'compute', monkeypatch)
    _, materials = material_setup(tmp_path / 'material', monkeypatch)
    rows = [materials[0], compute_rows[0], materials[1], compute_rows[1]]
    root = tmp_path / 'campaign'
    created = campaign.create(rows, root)
    assert created['counts'] == {'pending': 4} and len(list((root / 'apks').glob('*.apk'))) == 4
    for folder in ('compute', 'material'):
        target = (tmp_path / folder).resolve()
        assert target.is_relative_to(tmp_path.resolve())
        shutil.rmtree(target)
    monkeypatch.setattr(NativeCompiler, 'run', lambda *a: pytest.fail('Campaign execution must never compile'))
    renderer = Renderer(engine)
    first = campaign.run(context, root, renderer, max_items=2)
    assert first['counts'] == {'passed': 2, 'pending': 2}
    campaign.export(root, tmp_path / 'export')
    complete = campaign.run(context, tmp_path / 'export', renderer)
    assert complete['finished'] and complete['counts'] == {'passed': 2, 'rejected_outputs': 2}
    assert renderer.calls == [
        'material-baseline',
        'material-candidate',
        'material-probe',
        'material-restored',
        'compute-original',
        'compute-good',
        'material-baseline',
        'material-candidate',
        'material-probe',
        'material-restored',
        'compute-original',
        'compute-bad',
    ]
    assert len(complete['configurations']) == 3
    campaign.run(context, tmp_path / 'export', lambda: pytest.fail('Terminal rows must not open a device'))
    campaign.export(tmp_path / 'export', tmp_path / 'final')
    assert campaign.inspect(tmp_path / 'final')['counts'] == complete['counts']


def test_compute_import_is_explicit_and_rejects_other_apk(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    checked = campaign.run(context, root, Renderer(engine))
    imported = []
    for row, item in zip(checked['plan']['items'], checked['campaign']['items']):
        saved = {k: row[k] for k in rows[0]}
        saved.update(
            experiment=str(root / row['experiment']),
            baseline_apk=str(root / row['baseline_apk']),
            candidate_apk=str(root / row['candidate_apk']),
            validation_id=item['attempts'][-1]['validation_id'],
        )
        imported.append(saved)
    result = campaign.create(imported, tmp_path / 'retained')
    assert result['finished'] and all(i['attempts'][0]['origin'] == 'retained' for i in result['campaign']['items'])
    changed = copy.deepcopy(imported)
    changed[0]['candidate_apk'] = changed[1]['candidate_apk']
    with pytest.raises(ValueError, match='APK pair'):
        campaign.create(changed, tmp_path / 'wrong-apk')
    assert not (tmp_path / 'wrong-apk').exists()


@pytest.mark.parametrize(
    'extra', ['scene_plan', 'xr', 'map', 'material', 'probe_variant', 'channel_tolerance', 'probe_min_pixels', 'apk']
)
def test_compute_rejects_scene_options_before_snapshot(tmp_path, monkeypatch, extra):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    rows[0][extra] = {'scene_plan': {}, 'xr': False, 'channel_tolerance': 1, 'probe_min_pixels': 16}.get(
        extra, 'unexpected'
    )
    with pytest.raises(ValidationError):
        campaign.create(rows, tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


@pytest.mark.parametrize('code', ['Cancelled', 'Timeout'])
def test_compute_cancel_timeout_attempt_retained_and_resumable(tmp_path, monkeypatch, code):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    renderer = Renderer(engine)
    renderer.fail = CyToolError(code, 'controlled stop')
    with pytest.raises(CyToolError):
        campaign.run(context, root, renderer)
    assert campaign.inspect(root)['campaign']['items'][1]['state'] == 'pending'
    renderer.fail = None
    assert campaign.run(context, root, renderer, retry_errors=code == 'Timeout')['finished']


def test_original_oracle_failure_is_a_technical_error_not_candidate_rejection(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    renderer = Renderer(engine)
    renderer.reference_bad = True
    checked = campaign.run(context, root, renderer, max_items=1)
    assert checked['counts'] == {'error': 1, 'pending': 1} and renderer.calls == ['compute-original']


def test_compute_wrong_installed_apk_cannot_validate(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    renderer = Renderer(engine)
    renderer.applied_identity = {**apk_identity(rows[0]['baseline_apk']), 'apk_sha256': 'f' * 64}
    checked = campaign.run(context, root, renderer, max_items=1)
    assert checked['counts'] == {'error': 1, 'pending': 1}


@pytest.mark.parametrize('mutation', ['missing_link', 'wrong_link', 'hardware', 'baseline_readback', 'request'])
def test_compute_pair_evidence_is_independently_reverified(tmp_path, monkeypatch, mutation):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    checked = campaign.run(context, root, Renderer(engine), max_items=1)
    row = checked['plan']['items'][0]
    experiment = root / row['experiment']
    with History(experiment) as history:
        node = history.get(row['variant'])
        record = node['result']['android_validations'][-1]
        baseline = history.get(history.setting('baseline'))
        reference = baseline['result']['android_validations'][-1]
        if mutation == 'missing_link':
            record['reference_validation_id'] = None
        if mutation == 'wrong_link':
            record['reference_validation_id'] = 'missing'
        if mutation == 'hardware':
            file = experiment / record['directory'] / 'android-proof.json'
            proof = json.loads(file.read_text())
            proof['android']['firmware'] = 'changed'
            write_json(file, proof)
            record['receipt'] = proof
            record['files']['android-proof.json'] = digest(file)
        if mutation in ('missing_link', 'wrong_link', 'hardware'):
            node['result']['android_validations'][-1] = record
            history.finish(node['id'], node['status'], node['reason'], node['result'])
        if mutation == 'baseline_readback':
            (experiment / reference['directory'] / 'readbacks/65.bin').write_bytes(b'changed')
        if mutation == 'request':
            (experiment / record['directory'] / 'request.json').write_text('{}')
    with pytest.raises(ValueError):
        campaign.inspect(root)


def test_compute_preflight_rejects_unsupported_shader_before_worker(tmp_path, monkeypatch):
    context, rows, _ = setup(tmp_path / 'inputs', monkeypatch)

    def no_device():
        pytest.fail('Preflight must complete before device initialization')

    root = Path(rows[0]['experiment'])
    with History(root) as h:
        node = h.get(rows[0]['variant'])
        h.finish(node['id'], 'rejected_compile', 'controlled failure', node['result'])
    with pytest.raises(ValueError, match='Compile the original'):
        compute.validate(
            context, root, rows[0]['variant'], rows[0]['baseline_apk'], rows[0]['candidate_apk'], no_device
        )


def test_cytoolscore_defaults_do_not_add_scene_settings_to_compute(tmp_path, monkeypatch):
    from cyshaderforge.jobs import validate_parameters

    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    checked = validate_parameters(rows, campaign.items_schema())
    assert checked == rows and not any(k in checked[0] for k in ('xr', 'channel_tolerance', 'probe_min_pixels'))


@pytest.mark.parametrize(
    'selection',
    [{'shader_type': 'FUnrelatedCS'}, {'family': 'niagara'}, {'stage': 'pixel'}, {'shader_format': 'PCD3D_SM6'}],
)
def test_other_compute_context_is_not_silently_run_as_the_controlled_probe(tmp_path, monkeypatch, selection):
    context, rows, _ = setup(tmp_path / 'inputs', monkeypatch, selection)
    with pytest.raises(ValueError, match='Qualification Harness'):
        campaign.create(rows, tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


def test_different_native_harness_rejected_before_device_initialization(tmp_path, monkeypatch):
    context, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    monkeypatch.setattr(
        compute,
        'inspect_apk',
        lambda file: {**apk_identity(file), 'native_lib_sha256': ('f' if Path(file).name == 'good.apk' else 'e') * 64},
    )
    with pytest.raises(ValueError, match='harnesses differ'):
        compute.validate(
            context,
            rows[0]['experiment'],
            rows[0]['variant'],
            rows[0]['baseline_apk'],
            rows[0]['candidate_apk'],
            lambda: pytest.fail('No device before compatible harness preflight'),
        )
