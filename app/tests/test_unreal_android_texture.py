"""Declared texture plans, independent oracles and shared compute lifecycle (synthetic GPU)."""

import copy
import json
from pathlib import Path
import shutil
import struct

import pytest
from jsonschema import ValidationError
from cytools_core.schema import validate_parameters
from cyshaderforge import unreal, unreal_android, unreal_android_texture as texture, unreal_android_campaign as campaign
from cyshaderforge import unreal_texture_plan as plans, unreal_texture_readbacks as readbacks
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from test_unreal import capture
from test_unreal_scene_suite import JobContext, NativeCompiler
from test_unreal_android_campaign import apk_identity, setup as material_setup, Renderer as MaterialRenderer
from test_unreal_android_buffer import setup as buffer_setup, Renderer as BufferRenderer


def case(id, w, h, mip=0, multiplier=0xFFFFFFFF):
    values = []
    mw, mh = w, h
    level = 0
    while True:
        values.append([(level * 98317 + i * 17 + 0x80000000) & 0xFFFFFFFF for i in range(mw * mh)])
        if mw == mh == 1:
            break
        mw, mh = max(1, mw // 2), max(1, mh // 2)
        level += 1
    return dict(
        id=id, width=w, height=h, mips=values, mip_level=mip, multiplier=multiplier, addend=5, xor_mask=0x80000000
    )


def plan():
    return dict(
        schemaVersion=1,
        kind='CyShaderForge.UnrealTextureComputePlan',
        format='r32_uint',
        cases=[
            case('single', 1, 1),
            case('odd-mip', 17, 9, 1),
            case('group-exact', 8, 8),
            case('last-mip', 5, 3, 2),
            case('zero', 1, 9, 0, 0),
        ],
    )


def receipt(root, value, engine='5.5.4-test', output='a' * 40, fault=None, override=None):
    root.mkdir(parents=True, exist_ok=True)
    write_json(root.parent / 'compute-plan.json', value)
    rows = []
    for c in value['cases']:
        w, h = plans.extent(c)
        count = w * h
        expected = plans.expected(c)
        values = expected + [plans.SENTINEL] * 64
        if fault == 'bad':
            values[0] ^= 1
        if fault == 'guard':
            values[count] ^= 1
        if fault == 'wrong-mip' and c['mip_level'] > 0:
            prior = c['mip_level'] - 1
            pw, _ = plans.extent(c, prior)
            values[:count] = [
                ((c['mips'][prior][y * pw + x] * c['multiplier'] + c['addend']) & 0xFFFFFFFF) ^ c['xor_mask']
                for y in range(h)
                for x in range(w)
            ]
        file = root / ('texture-' + c['id'] + '.bin')
        file.write_bytes(struct.pack('<' + 'I' * len(values), *values))
        rows.append(
            dict(
                id=c['id'],
                count=count,
                width=w,
                height=h,
                mip_level=c['mip_level'],
                guard_elements=64,
                dispatch_groups_x=(w + 7) // 8,
                dispatch_groups_y=(h + 7) // 8,
                file=file.name,
                passed=values == expected + [plans.SENTINEL] * 64,
            )
        )
    raw = dict(
        schemaVersion=1,
        workload_id=readbacks.WORKLOAD,
        shader_type=readbacks.SHADER,
        format='r32_uint',
        real_rhi=True,
        requires_cooked_data=True,
        backend='Vulkan',
        gpu='Synthetic',
        driver_version='Synthetic',
        engine_version=engine,
        output_hash=output,
        resident_output_hash='a' * 40,
        compute_plan=value,
        compute_plan_sha256=digest(root.parent / 'compute-plan.json'),
        cases=rows,
        passed=all(r['passed'] for r in rows),
        runtime_override=override or dict(hooks_compiled=True, requested=False, loaded=False, applied=0),
        benchmarked=False,
    )
    write_json(root / 'texture-readbacks.json', raw)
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
        for code in ('good', 'bad', 'wrong-mip', 'guard')
    }
    apk = root / 'fixture.apk'
    apk.write_bytes(b'synthetic texture package')
    return (
        context,
        [
            dict(
                id=code,
                kind='texture_compute',
                experiment=str(experiment),
                variant=vid,
                apk=str(apk),
                compute_plan=plan(),
            )
            for code, vid in variants.items()
        ],
        value['engine_version'],
    )


class Renderer:
    def __init__(self, engine):
        self.engine = engine
        self.calls = []
        self.mutate = None
        self.original_bad = False

    def run(self, context, p):
        role = Path(p['destination']).name
        self.calls.append(role)
        root = Path(p['destination'])
        override = p.get('_shader_override')
        ack = dict(hooks_compiled=True, requested=bool(override), loaded=bool(override), applied=int(bool(override)))
        fault = 'bad' if self.original_bad and role == 'baseline' else None
        if override:
            selected = {k: v for k, v in override.items() if k != 'artifact'}
            write_json(root / 'runtime-override.json', selected)
            ack.update(selected, request_sha256=digest(root / 'runtime-override.json'))
            fault = Path(override['artifact']).read_text()
        raw = receipt(root / 'readbacks', p['compute_plan'], self.engine, p['expected_output_hash'], fault, ack)
        if self.mutate:
            self.mutate(raw, role)
            write_json(root / 'readbacks/texture-readbacks.json', raw)
        checked = readbacks.verify(
            root / 'readbacks', expected_plan=p['compute_plan'], expected_output_hash=p['expected_output_hash']
        )
        checked.update(android={'firmware': 'synthetic', 'adb_device_sha256': 'd' * 64}, apk=apk_identity(p['apk']))
        write_json(root / 'android-proof.json', checked)
        return {'ok': True}


def test_odd_mip_dimensions_full_chain_and_uint32_oracle():
    p = plan()
    assert plans.validate(p) == p
    assert plans.extent(p['cases'][1]) == (8, 4) and plans.extent(p['cases'][3]) == (1, 1)
    c = case('overflow', 1, 1)
    c['mips'] = [[0xFFFFFFFF]]
    assert plans.expected(c) == [0x80000006]


@pytest.mark.parametrize(
    'mutation',
    [
        lambda p: p.update(schemaVersion=1.0),
        lambda p: p.update(format='r32_float'),
        lambda p: p.update(cases=[]),
        lambda p: p['cases'][0].update(width=0),
        lambda p: p['cases'][0].update(height=257),
        lambda p: p['cases'][0].update(width=1.0),
        lambda p: p['cases'][0].update(multiplier=True),
        lambda p: p['cases'][0].update(id='../escape'),
        lambda p: p['cases'][1].update(id='SINGLE'),
        lambda p: p['cases'][0].update(mips=[[False]]),
        lambda p: p['cases'][0].update(mips=[[1.0]]),
        lambda p: p['cases'][0].update(mips=[[-1]]),
        lambda p: p['cases'][0].update(mips=[[2**32]]),
        lambda p: p['cases'][1]['mips'].pop(),
        lambda p: p['cases'][1]['mips'][1].pop(),
        lambda p: p['cases'][0].update(mip_level=1),
        lambda p: p['cases'][0].update(extra=True),
    ],
)
def test_invalid_texture_plan_rejected(mutation):
    p = plan()
    mutation(p)
    with pytest.raises(ValueError):
        plans.validate(p)


def test_aggregate_texture_budget_and_file_limit(tmp_path):
    p = plan()
    p['cases'] = [case(str(i), 256, 256) for i in range(4)]
    with pytest.raises(ValueError, match='budget'):
        plans.validate(p)
    file = tmp_path / 'plan.json'
    file.write_bytes(b' ' * (plans.MAX_BYTES + 1))
    with pytest.raises(ValueError, match='4 MiB'):
        plans.load(file)


@pytest.mark.parametrize('fault', [None, 'bad', 'wrong-mip', 'guard'])
def test_raw_texture_outputs_mips_and_guards_are_checked_independently(tmp_path, fault):
    receipt(tmp_path / 'readbacks', plan(), fault=fault)
    checked = readbacks.verify(tmp_path / 'readbacks', expected_plan=plan(), expected_output_hash='a' * 40)
    assert checked['passed'] == (fault is None) and checked['benchmarked'] is False and checked['gain_claim'] is None
    assert sum(c['guard_failures'] for c in checked['cases']) == (5 if fault == 'guard' else 0)
    assert sum(not c['passed'] for c in checked['cases']) == (0 if fault is None else 2 if fault == 'wrong-mip' else 5)


@pytest.mark.parametrize(
    'mutation',
    [
        lambda r: r['cases'].pop(),
        lambda r: r['cases'].reverse(),
        lambda r: r['cases'][0].update(width=2),
        lambda r: r['cases'][1].update(mip_level=0),
        lambda r: r['cases'][1].update(dispatch_groups_y=2),
        lambda r: r['cases'][0].update(file='../escape'),
        lambda r: r['cases'][1].update(file=r['cases'][0]['file']),
        lambda r: r.update(format='r32_float'),
        lambda r: r.update(compute_plan_sha256='f' * 64),
        lambda r: r.update(output_hash='f' * 40),
        lambda r: r.update(passed=False),
        lambda r: r.update(runtime_override={}),
    ],
)
def test_raw_texture_receipt_cannot_change_coverage_dimensions_or_identity(tmp_path, mutation):
    root = tmp_path / 'readbacks'
    raw = receipt(root, plan())
    mutation(raw)
    write_json(root / 'texture-readbacks.json', raw)
    with pytest.raises((ValueError, FileNotFoundError)):
        readbacks.verify(root, expected_plan=plan(), expected_output_hash='a' * 40)


def test_plan_bytes_and_output_bytes_are_rechecked(tmp_path):
    root = tmp_path / 'readbacks'
    raw = receipt(root, plan())
    file = root / raw['cases'][0]['file']
    values = bytearray(file.read_bytes())
    values[0] ^= 1
    file.write_bytes(values)
    with pytest.raises(ValueError, match='verdict'):
        readbacks.verify(root)
    receipt(root, plan())
    file = tmp_path / 'compute-plan.json'
    file.write_text(file.read_text() + ' ')
    with pytest.raises(ValueError, match='plan differs'):
        readbacks.verify(root)


def test_texture_campaign_snapshot_export_resume_history_memory(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    root = tmp_path / 'campaign'
    assert validate_parameters(rows, campaign.items_schema()) == rows
    campaign.create(rows, root)
    preview = campaign.preview(root)
    assert preview['processes'] == 12 and preview['planned_readbacks'] == 60 and len(preview['apks']) == 1
    shutil.rmtree(tmp_path / 'inputs')
    renderer = Renderer(engine)
    first = campaign.run(context, root, renderer, max_items=1)
    assert first['counts'] == {'passed': 1, 'pending': 3}
    campaign.export(root, tmp_path / 'export')
    final = campaign.run(context, tmp_path / 'export', renderer)
    assert (
        final['counts'] == {'passed': 1, 'rejected_outputs': 3}
        and renderer.calls == ['baseline', 'candidate', 'restored'] * 4
    )
    assert len(final['configurations']) == 1
    from cyshaderforge.memory import TransformationMemory

    memory = TransformationMemory(tmp_path / 'memory')
    for row in final['plan']['items']:
        experiment = tmp_path / 'export' / row['experiment']
        report = unreal.report(experiment)
        node = next(n for n in report['variants'] if n['id'] == row['variant'])
        assert node['status'] == 'compiled'
        item = memory.record(experiment, row['variant'])
        assert item['pattern']['statistics']['wins'] == 0
        assert item['outcome'] == ('validated_only' if row['id'] == 'good' else 'rejected_host_validation')
        prompt = unreal.prepare(experiment, row['variant'])['prompt']
        assert prompt['android_texture_workload']['operation'] == 'unreal_android_texture_validate'
        assert prompt['android_texture_feedback'][-1]['state'] == (
            'passed' if row['id'] == 'good' else 'rejected_outputs'
        )
        from cyshaderforge.unreal_validation import workloads

        assert next(w for w in workloads(experiment)['workloads'] if w['id'] == texture.WORKLOAD)['applicable']
    campaign.run(context, tmp_path / 'export', lambda: pytest.fail('Completed texture row opened device'))
    campaign.export(tmp_path / 'export', tmp_path / 'final')
    assert campaign.inspect(tmp_path / 'final')['counts'] == final['counts']


@pytest.mark.parametrize(
    'key,value', [('applied', 0), ('context_id', 'f' * 64), ('request_sha256', 'f' * 64), ('loaded', False)]
)
def test_texture_substitution_identity_is_bound_to_the_native_compilation(tmp_path, monkeypatch, key, value):
    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    row = rows[0]
    renderer = Renderer(engine)
    renderer.mutate = lambda r, role: r['runtime_override'].update({key: value}) if role == 'candidate' else None
    with pytest.raises(ValueError):
        texture.validate(context, row['experiment'], row['variant'], row['apk'], plan(), renderer)
    node = next(n for n in unreal.report(row['experiment'])['variants'] if n['id'] == row['variant'])
    assert node['result']['android_texture_validations'][-1]['state'] == 'error'


def test_bad_original_is_inconclusive_and_wrong_plan_never_opens_worker(tmp_path, monkeypatch):
    from cyshaderforge.unreal_compute_plan import validate as validate_buffer
    from test_unreal_android_buffer import plan as buffer_plan

    context, rows, engine = setup(tmp_path / 'inputs', monkeypatch)
    row = rows[0]
    renderer = Renderer(engine)
    renderer.original_bad = True
    result = texture.validate(context, row['experiment'], row['variant'], row['apk'], plan(), renderer)
    assert result['validation']['state'] == 'inconclusive'
    with pytest.raises(ValueError):
        texture.validate(
            context,
            row['experiment'],
            row['variant'],
            row['apk'],
            buffer_plan(),
            lambda: pytest.fail('Wrong ABI opened worker'),
        )
    with pytest.raises(ValueError):
        validate_buffer(plan())


@pytest.mark.parametrize(
    'field',
    ['scene_plan', 'map', 'material', 'probe_variant', 'xr', 'channel_tolerance', 'baseline_apk', 'candidate_apk'],
)
def test_texture_rows_reject_unrelated_workload_options_before_copy(tmp_path, monkeypatch, field):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    rows[0][field] = {'scene_plan': {}, 'xr': False, 'channel_tolerance': 1}.get(field, 'unexpected')
    with pytest.raises(ValidationError):
        campaign.create(rows, tmp_path / 'invalid')
    assert not (tmp_path / 'invalid').exists()


def test_mixed_material_buffer_texture_rows_share_one_ledger(tmp_path, monkeypatch):
    context, rows, engine = setup(tmp_path / 'textures', monkeypatch)
    _, buffers, _ = buffer_setup(tmp_path / 'buffers', monkeypatch)
    _, materials = material_setup(tmp_path / 'materials', monkeypatch)
    rows = [rows[0], buffers[1], materials[0], rows[2]]
    for index, row in enumerate(rows):
        row['id'] = str(index) + '-' + row['id']

    class Mixed:
        def __init__(self):
            self.texture = Renderer(engine)
            self.buffer = BufferRenderer(engine)
            self.material = MaterialRenderer()
            self.modes = []

        def run(self, ctx, p):
            self.modes.append(p['mode'])
            return getattr(self, {'texture': 'texture', 'buffer': 'buffer', 'scene': 'material'}[p['mode']]).run(ctx, p)

    root = tmp_path / 'campaign'
    campaign.create(rows, root)
    renderer = Mixed()
    result = campaign.run(context, root, renderer)
    assert result['counts'] == {'passed': 2, 'rejected_outputs': 2}
    assert renderer.modes == ['texture'] * 3 + ['buffer'] * 3 + ['scene'] * 4 + ['texture'] * 3
    assert len(result['configurations']) == 3


def test_texture_file_alias_preserves_frozen_mip_data(tmp_path, monkeypatch):
    _, rows, _ = setup(tmp_path / 'inputs', monkeypatch)
    value = rows[0].pop('compute_plan')
    write_json(tmp_path / 'texture.json', value)
    rows[0]['compute_plan_file'] = 'texture.json'
    write_json(tmp_path / 'rows.json', [rows[0]])
    loaded = campaign.items_from_file(tmp_path / 'rows.json')
    assert loaded[0]['compute_plan'] == value
    root = tmp_path / 'campaign'
    campaign.create(loaded, root)
    file = root / 'items/good/compute-plan.json'
    p = json.loads(file.read_text())
    p['cases'][0]['mips'][0][0] ^= 1
    write_json(file, p)
    with pytest.raises(ValueError, match='plan snapshot'):
        campaign.preview(root)
