"""Declared buffer inputs, raw oracles and portable campaigns; synthetic GPU only."""

import copy
import json
from pathlib import Path
import shutil
import struct

import pytest
from jsonschema import ValidationError
from cyshaderforge import unreal, unreal_android, unreal_android_buffer as buffer, unreal_android_campaign as campaign
from cyshaderforge import unreal_compute_plan as plans, unreal_buffer_readbacks as readbacks
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from test_unreal import capture
from test_unreal_scene_suite import JobContext, NativeCompiler
from test_unreal_android_campaign import apk_identity


def plan():
    return {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealBufferComputePlan',
        'cases': [
            {'id': 'empty', 'inputs': [], 'multiplier': 0xFFFFFFFF, 'addend': 5, 'xor_mask': 0x80000000},
            {
                'id': 'overflow',
                'inputs': [0, 1, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF],
                'multiplier': 0xFFFFFFFF,
                'addend': 5,
                'xor_mask': 0x80000000,
            },
            {'id': 'partial', 'inputs': list(range(65)), 'multiplier': 0, 'addend': 0xFFFFFFFF, 'xor_mask': 1},
        ],
    }


def receipt(root, value, engine='5.5.4-test', output='a' * 40, fault=None, override=None):
    root.mkdir(parents=True, exist_ok=True)
    write_json(root.parent / 'compute-plan.json', value)
    rows = []
    for case in value['cases']:
        expected = plans.expected(case)
        count = len(expected)
        values = expected + [plans.SENTINEL] * 64
        if fault == 'bad' and count:
            values[0] ^= 1
        if fault == 'guard':
            values[count] ^= 1
        file = root / ('buffer-' + case['id'] + '.bin')
        file.write_bytes(struct.pack('<' + 'I' * len(values), *values))
        rows.append(
            {
                'id': case['id'],
                'count': count,
                'guard_elements': 64,
                'dispatch_groups_x': max(1, (count + 63) // 64),
                'file': file.name,
                'passed': values == expected + [plans.SENTINEL] * 64,
            }
        )
    raw = {
        'schemaVersion': 1,
        'workload_id': readbacks.WORKLOAD,
        'shader_type': readbacks.SHADER,
        'real_rhi': True,
        'requires_cooked_data': True,
        'backend': 'Vulkan',
        'gpu': 'Synthetic',
        'driver_version': 'Synthetic',
        'engine_version': engine,
        'output_hash': output,
        'resident_output_hash': 'a' * 40,
        'compute_plan': value,
        'compute_plan_sha256': digest(root.parent / 'compute-plan.json'),
        'cases': rows,
        'passed': all(r['passed'] for r in rows),
        'runtime_override': override or {'hooks_compiled': True, 'requested': False, 'loaded': False, 'applied': 0},
        'benchmarked': False,
    }
    write_json(root / 'buffer-readbacks.json', raw)
    return raw


def setup(root, monkeypatch):
    monkeypatch.setattr(unreal_android, 'inspect_apk', apk_identity)
    root.mkdir(parents=True)
    cap = capture(root, 'global', 'compute')
    value = unreal.load_capture(cap)
    value['selection'].update(shader_type=readbacks.SHADER, shader_format='SF_VULKAN_ES31_ANDROID', entry='MainCS')
    write_json(cap / 'capture.json', value)
    context = JobContext(root / 'job')
    experiment = root / 'experiment'
    unreal.create(context, cap, experiment)
    variants = {
        code: unreal.propose(context, experiment, code, NativeCompiler(), 'engine', 'host')['variant']
        for code in ('good', 'bad', 'guard')
    }
    apk = root / 'fixture.apk'
    apk.write_bytes(b'synthetic buffer package')
    rows = [
        {
            'id': code,
            'kind': 'buffer_compute',
            'experiment': str(experiment),
            'variant': vid,
            'apk': str(apk),
            'compute_plan': plan(),
        }
        for code, vid in variants.items()
    ]
    return context, rows, value['engine_version']


class Renderer:
    def __init__(self, engine):
        self.engine = engine
        self.calls = []
        self.mutate = None
        self.fail = None
        self.original_bad = False

    def run(self, context, p):
        role = Path(p['destination']).name
        self.calls.append(role)
        if self.fail:
            raise self.fail
        root = Path(p['destination'])
        override = p.get('_shader_override')
        ack = {
            'hooks_compiled': True,
            'requested': bool(override),
            'loaded': bool(override),
            'applied': int(bool(override)),
        }
        fault = 'bad' if self.original_bad and role == 'baseline' else None
        if override:
            selected = {k: v for k, v in override.items() if k != 'artifact'}
            write_json(root / 'runtime-override.json', selected)
            ack.update(selected, request_sha256=digest(root / 'runtime-override.json'))
            fault = Path(override['artifact']).read_text()
        raw = receipt(root / 'readbacks', p['compute_plan'], self.engine, p['expected_output_hash'], fault, ack)
        if self.mutate:
            self.mutate(raw, role)
            write_json(root / 'readbacks/buffer-readbacks.json', raw)
        checked = readbacks.verify(
            root / 'readbacks', expected_plan=p['compute_plan'], expected_output_hash=p['expected_output_hash']
        )
        checked.update(android={'firmware': 'synthetic', 'adb_device_sha256': 'd' * 64}, apk=apk_identity(p['apk']))
        write_json(root / 'android-proof.json', checked)
        return {'ok': True}


def test_plan_uint32_overflow_empty_and_zero_multiplier():
    p = plan()
    assert plans.validate(p) == p
    assert plans.expected(p['cases'][0]) == []
    assert plans.expected(p['cases'][1]) == [0x80000005, 0x80000004, 6, 5, 0x80000006]
    assert set(plans.expected(p['cases'][2])) == {0xFFFFFFFE}


@pytest.mark.parametrize(
    'mutation',
    [
        lambda p: p.update(schemaVersion=1.0),
        lambda p: p.update(extra=True),
        lambda p: p.update(cases=[]),
        lambda p: p['cases'][1].update(id='EMPTY'),
        lambda p: p['cases'][0].update(id='../escape'),
        lambda p: p['cases'][0].update(multiplier=True),
        lambda p: p['cases'][0].update(addend=1.0),
        lambda p: p['cases'][0].update(xor_mask=2**32),
        lambda p: p['cases'][0].update(inputs=[-1]),
        lambda p: p['cases'][0].update(inputs=[False]),
        lambda p: p['cases'][0].update(inputs=[0] * 65537),
    ],
)
def test_invalid_plan_rejected(mutation):
    p = plan()
    mutation(p)
    with pytest.raises(ValueError):
        plans.validate(p)


def test_plan_aggregate_budget_and_file_limit(tmp_path):
    p = plan()
    p['cases'] = [{**p['cases'][0], 'id': str(i), 'inputs': [0] * 65536} for i in range(5)]
    with pytest.raises(ValueError, match='budget'):
        plans.validate(p)
    file = tmp_path / 'large.json'
    file.write_bytes(b' ' * (plans.MAX_BYTES + 1))
    with pytest.raises(ValueError, match='4 MiB'):
        plans.load(file)


@pytest.mark.parametrize('fault', ['bad', 'guard', None])
def test_raw_oracle_distinguishes_wrong_outputs_from_guards(tmp_path, fault):
    receipt(tmp_path / 'readbacks', plan(), fault=fault)
    result = readbacks.verify(tmp_path / 'readbacks', expected_plan=plan(), expected_output_hash='a' * 40)
    assert result['passed'] == (fault is None) and not result['benchmarked'] and result['gain_claim'] is None
    assert sum(c['failed_elements'] for c in result['cases']) == (2 if fault == 'bad' else 0)
    assert sum(c['guard_failures'] for c in result['cases']) == (3 if fault == 'guard' else 0)


@pytest.mark.parametrize(
    'mutation',
    [
        lambda r: r['cases'].pop(),
        lambda r: r['cases'].reverse(),
        lambda r: r['cases'][0].update(guard_elements=63),
        lambda r: r['cases'][2].update(dispatch_groups_x=1),
        lambda r: r['cases'][0].update(file='../escape'),
        lambda r: r['cases'][1].update(file=r['cases'][0]['file']),
        lambda r: r.update(passed=False),
        lambda r: r.update(compute_plan_sha256='0' * 64),
        lambda r: r.update(output_hash='0' * 40),
        lambda r: r.update(runtime_override={}),
        lambda r: r.update(real_rhi=False),
    ],
)
def test_raw_receipt_rejects_forged_coverage_and_identity(tmp_path, mutation):
    root = tmp_path / 'readbacks'
    raw = receipt(root, plan())
    mutation(raw)
    write_json(root / 'buffer-readbacks.json', raw)
    with pytest.raises((ValueError, FileNotFoundError)):
        readbacks.verify(root, expected_plan=plan(), expected_output_hash='a' * 40)


def test_plan_bytes_and_retained_native_verdict_are_independently_verified(tmp_path):
    root = tmp_path / 'readbacks'
    receipt(root, plan())
    write_json(tmp_path / 'compute-plan.json', {**plan(), 'schemaVersion': 1})
    (tmp_path / 'compute-plan.json').write_text((tmp_path / 'compute-plan.json').read_text() + ' ')
    with pytest.raises(ValueError, match='plan differs'):
        readbacks.verify(root)
    raw = receipt(root, plan())
    file = root / raw['cases'][1]['file']
    data = bytearray(file.read_bytes())
    data[0] ^= 1
    file.write_bytes(data)
    with pytest.raises(ValueError, match='verdict'):
        readbacks.verify(root)


def test_buffer_campaign_preview_sequential_export_resume_memory(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    before = digest(root / 'campaign.json')
    preview = campaign.preview(root)
    assert preview['processes'] == 9 and preview['planned_readbacks'] == 27 and len(preview['apks']) == 1
    assert digest(root / 'campaign.json') == before
    shutil.rmtree(tmp_path / 'inputs')
    renderer = Renderer(engine)
    first = campaign.run(context, root, renderer, max_items=1)
    assert first['counts'] == {'passed': 1, 'pending': 2}
    campaign.export(root, tmp_path / 'export')
    final = campaign.run(context, tmp_path / 'export', renderer)
    assert final['counts'] == {'passed': 1, 'rejected_outputs': 2}
    assert renderer.calls == ['baseline', 'candidate', 'restored'] * 3
    assert len(final['configurations']) == 1
    from cyshaderforge.memory import TransformationMemory

    memory = TransformationMemory(tmp_path / 'memory')
    for row in final['plan']['items']:
        experiment = tmp_path / 'export' / row['experiment']
        data = unreal.report(experiment)
        node = next(n for n in data['variants'] if n['id'] == row['variant'])
        assert node['status'] == 'compiled'
        item = memory.record(experiment, row['variant'])
        assert item['pattern']['statistics']['wins'] == 0
        assert item['outcome'] == ('validated_only' if row['id'] == 'good' else 'rejected_host_validation')
        prompt = unreal.prepare(experiment, row['variant'])['prompt']
        assert prompt['android_buffer_workload']['operation'] == 'unreal_android_buffer_validate'
        from cyshaderforge.unreal_validation import workloads

        assert next(w for w in workloads(experiment)['workloads'] if w['id'] == buffer.WORKLOAD)['applicable']
        assert prompt['android_buffer_feedback'][-1]['state'] == (
            'passed' if row['id'] == 'good' else 'rejected_outputs'
        )
    campaign.run(context, tmp_path / 'export', lambda: pytest.fail('Completed rows must not open ADB'))
    campaign.export(tmp_path / 'export', tmp_path / 'final')
    assert campaign.inspect(tmp_path / 'final')['counts'] == final['counts']
    node = final['plan']['items'][0]
    snapshot = tmp_path / 'export' / node['experiment']
    data = unreal.report(snapshot)
    record = next(n for n in data['variants'] if n['id'] == node['variant'])['result']['android_buffer_validations'][-1]
    file = snapshot / record['directory'] / 'candidate/readbacks/buffer-empty.bin'
    file.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='evidence changed'):
        unreal.report(snapshot)


@pytest.mark.parametrize(
    'field',
    ['scene_plan', 'map', 'xr', 'material', 'probe_variant', 'baseline_apk', 'candidate_apk', 'channel_tolerance'],
)
def test_buffer_rows_reject_other_workload_options_before_snapshot(tmp_path, monkeypatch, field):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    rows[0][field] = {'scene_plan': {}, 'xr': False, 'channel_tolerance': 1}.get(field, 'unexpected')
    with pytest.raises(ValidationError):
        campaign.create(rows, tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


@pytest.mark.parametrize(
    'key,value',
    [
        ('applied', 0),
        ('context_id', 'f' * 64),
        ('artifact_sha256', 'f' * 64),
        ('request_sha256', 'f' * 64),
        ('loaded', False),
    ],
)
def test_substitution_ack_must_match_compiled_candidate(tmp_path, monkeypatch, key, value):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    renderer = Renderer(engine)
    renderer.mutate = lambda r, role: r['runtime_override'].update({key: value}) if role == 'candidate' else None
    row = rows[0]
    with pytest.raises(ValueError):
        buffer.validate(context, row['experiment'], row['variant'], row['apk'], plan(), renderer)
    data = unreal.report(row['experiment'])
    node = next(n for n in data['variants'] if n['id'] == row['variant'])
    assert node['result']['android_buffer_validations'][-1]['state'] == 'error'


def test_bad_original_is_inconclusive_and_wrong_capture_never_opens_worker(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    row = rows[0]
    renderer = Renderer(engine)
    renderer.original_bad = True
    result = buffer.validate(context, row['experiment'], row['variant'], row['apk'], plan(), renderer)
    assert result['validation']['state'] == 'inconclusive' and not result['passed']
    with History(Path(row['experiment'])) as h:
        # Change only the compiled identity, retaining a self-consistent compilation receipt.
        baseline = h.get(h.setting('baseline'))
        baseline['result']['compilation']['output_hash'] = '0' * 40
        path = Path(baseline['result']['artifact']).parent / 'compilation.json'
        write_json(path, baseline['result']['compilation'])
        baseline['result']['compilation_receipt_sha256'] = digest(path)
        h.finish(baseline['id'], baseline['status'], baseline['reason'], baseline['result'])
    with pytest.raises(ValueError):
        buffer.validate(
            context,
            row['experiment'],
            row['variant'],
            row['apk'],
            plan(),
            lambda: pytest.fail('Bad preflight opened worker'),
        )


def test_relative_file_loader_freezes_compute_plan(tmp_path, monkeypatch):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    p = rows[0].pop('compute_plan')
    write_json(tmp_path / 'inputs.json', p)
    rows[0]['compute_plan_file'] = 'inputs.json'
    write_json(tmp_path / 'rows.json', [rows[0]])
    loaded = campaign.items_from_file(tmp_path / 'rows.json')
    assert loaded[0]['compute_plan'] == p
    root = tmp_path / 'campaign'
    campaign.create(loaded, root)
    frozen = root / 'items/good/compute-plan.json'
    write_json(frozen, {**p, 'cases': p['cases'][:1]})
    with pytest.raises(ValueError, match='compute plan snapshot'):
        campaign.preview(root)


def test_core_defaults_preserve_buffer_row_and_reject_invalid_inputs_before_worker(tmp_path, monkeypatch):
    from cyshaderforge.jobs import validate_parameters

    context, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    assert validate_parameters(rows, campaign.items_schema()) == rows
    p = plan()
    p['cases'][0]['multiplier'] = True
    with pytest.raises(ValueError):
        buffer.validate(
            context,
            rows[0]['experiment'],
            rows[0]['variant'],
            rows[0]['apk'],
            p,
            lambda: pytest.fail('Invalid input opened device worker'),
        )


def test_campaign_plan_budget_rejects_before_snapshot(tmp_path, monkeypatch):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    p = plan()
    p['cases'] = [{**p['cases'][0], 'id': str(i), 'inputs': [0xFFFFFFFF] * 65536} for i in range(2)]
    plans.validate(p)
    items = [{**rows[0], 'id': str(i), 'compute_plan': p} for i in range(3)]
    with pytest.raises(ValueError, match='plan exceeds 8 MiB'):
        campaign.create(items, tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


@pytest.mark.parametrize('code', ['Cancelled', 'Timeout'])
def test_buffer_error_attempt_and_resume_preserve_provenance(tmp_path, monkeypatch, code):
    from cyshaderforge.jobs import CyToolError

    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    campaign.create(rows[:1], root)
    renderer = Renderer(engine)
    renderer.fail = CyToolError(code, 'controlled interruption')
    with pytest.raises(CyToolError):
        campaign.run(context, root, renderer)
    saved = campaign.inspect(root)
    assert saved['campaign']['items'][0]['attempts'][0]['origin'] == 'run'
    renderer.fail = None
    final = campaign.run(context, root, renderer, retry_errors=True)
    assert final['counts'] == {'passed': 1} and len(final['campaign']['items'][0]['attempts']) == 2
