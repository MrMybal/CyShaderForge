"""Scene bundle integrity and independent readback decisions; synthetic, no GPU claim."""

from pathlib import Path
import copy
import json
import math
import struct
import pytest
from cyshaderforge import unreal_scene as scene
from cyshaderforge.project import digest, write_json


def bundle(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / 'map.umap').write_bytes(b'map')
    (root / 'material.uasset').write_bytes(b'material')
    value = {
        'schemaVersion': 1,
        'kind': 'unreal_scene_v1',
        'engine_version': '5.5.4-40574608+++UE5+Release-5.5',
        'map': '/Game/Test/Scene',
        'material': '/Game/Test/Material',
        'assets': [
            {'package': p, 'extension': e, 'file': f, 'sha256': digest(root / f)}
            for p, e, f in (
                ('/Game/Test/Scene', '.umap', 'map.umap'),
                ('/Game/Test/Material', '.uasset', 'material.uasset'),
            )
        ],
        'resident_shaders': [
            {
                'shader_type': 'TBasePassPSFNoLightMapPolicy',
                'vertex_factory': 'FLocalVertexFactory',
                'permutation_id': 0,
                'output_hash': 'a' * 40,
            }
        ],
        'warmup_frames': 2,
        'comparison': {'absolute': 0.0001, 'relative': 0.0001},
        'cases': [
            {'id': 'front', 'width': 2, 'height': 2, 'location': [180, 0, 0], 'rotation': [0, 180, 0], 'fov': 60},
            {'id': 'side', 'width': 3, 'height': 2, 'location': [180, 70, 0], 'rotation': [0, 200, 0], 'fov': 60},
        ],
    }
    write_json(root / 'scene.json', value)
    return value


def readbacks(root):
    value = bundle(root / 'scene')
    outputs = []
    write_json(root / 'request.json', {'resident_output_hash': 'a' * 40})
    hashes = {'baseline': 'a' * 40, 'candidate': 'a' * 40, 'probe': 'b' * 40, 'repeat': 'a' * 40, 'restored': 'a' * 40}
    for role in ('baseline', 'candidate', 'probe'):
        write_json(root / 'inputs' / role / 'compilation.json', {'output_hash': hashes[role]})
    for phase in scene.PHASES:
        for case in value['cases']:
            values = [0.25, 0.5, 0.75, 1.0] * (case['width'] * case['height'])
            if phase == 'probe':
                values[0] += 4
            file = root / (phase + '-' + case['id'] + '.rgba32f')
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
                    'rhi_shader_hash': hashes[phase],
                }
            )
    receipt = {
        'schemaVersion': 1,
        'workload_id': scene.WORKLOAD,
        'scene_sha256': digest(root / 'scene/scene.json'),
        'request_sha256': 'a' * 64,
        'engine_version': value['engine_version'],
        'substitution': 'isolated_editor_inline_code_v1',
        'benchmarked': False,
        'cook_enabled': False,
        'backend': 'D3D12',
        'hardware': {
            'name': 'Synthetic',
            'vendor_id': 4318,
            'device_id': 1,
            'driver_version': 'test',
            'user_driver_version': 'test',
            'driver_date': 'test',
        },
        'outputs': outputs,
    }
    return value, receipt


def change(root, receipt, phase, id, index, value):
    row = next(r for r in receipt['outputs'] if (r['phase'], r['id']) == (phase, id))
    file = root / row['file']
    values = list(struct.unpack('<' + 'f' * (file.stat().st_size // 4), file.read_bytes()))
    values[index] = value
    file.write_bytes(struct.pack('<' + 'f' * len(values), *values))
    row['sha256'] = digest(file)


def test_correct_probe_and_restoration(tmp_path):
    value, receipt = readbacks(tmp_path)
    checked = scene.check(tmp_path, receipt, value, 'a' * 64)
    assert checked['passed'] and checked['stable'] and checked['shader_exercised']
    assert len(checked['cases']) == 2


def test_shader_identity_encoding_tracks_unreal_58(tmp_path):
    value = bundle(tmp_path)
    value['engine_version'] = '5.8.3-58210709+++UE5+Release-5.8'
    write_json(tmp_path / 'scene.json', value)
    with pytest.raises(ValueError, match='encoding differs'):
        scene.load(tmp_path / 'scene.json')
    value['resident_shaders'][0]['output_hash'] = 'a' * 16
    write_json(tmp_path / 'scene.json', value)
    assert scene.load(tmp_path / 'scene.json')['resident_shaders'][0]['output_hash'] == 'a' * 16


@pytest.mark.parametrize('phase', ['candidate', 'repeat', 'restored'])
def test_changed_candidate_or_reference_is_rejected(tmp_path, phase):
    value, receipt = readbacks(tmp_path)
    change(tmp_path, receipt, phase, 'side', 0, 0.75)
    checked = scene.check(tmp_path, receipt, value, 'a' * 64)
    assert not checked['passed'] and not checked['cases'][1]['passed']
    assert checked['stable'] == (phase == 'candidate')


@pytest.mark.parametrize('phase', scene.PHASES)
@pytest.mark.parametrize('invalid', [float('nan'), float('inf'), float('-inf')])
def test_nonfinite_never_passes(tmp_path, phase, invalid):
    value, receipt = readbacks(tmp_path)
    change(tmp_path, receipt, phase, 'front', 1, invalid)
    assert not scene.check(tmp_path, receipt, value, 'a' * 64)['passed']


def test_probe_must_exercise_every_camera(tmp_path):
    value, receipt = readbacks(tmp_path)
    change(tmp_path, receipt, 'probe', 'side', 0, 0.25)
    checked = scene.check(tmp_path, receipt, value, 'a' * 64)
    assert not checked['passed'] and not checked['shader_exercised'] and checked['stable']


@pytest.mark.parametrize(
    'mutation',
    [
        lambda r: r['outputs'].pop(),
        lambda r: r['outputs'].append(copy.deepcopy(r['outputs'][0])),
        lambda r: r['outputs'][0].update(id='unknown'),
        lambda r: r['outputs'][0].update(file=r['outputs'][1]['file']),
        lambda r: r['outputs'][0].update(width=5),
        lambda r: r.update(request_sha256='b' * 64),
        lambda r: r.update(scene_sha256='b' * 64),
        lambda r: r.update(engine_version='5.6.0-1'),
        lambda r: r.update(benchmarked=True),
        lambda r: r.update(cook_enabled=True),
        lambda r: r.update(backend='Null'),
        lambda r: r['hardware'].pop('driver_version'),
        lambda r: r['outputs'][0].update(rhi_shader_hash='0' * 40),
    ],
)
def test_receipt_tampering_rejected(tmp_path, mutation):
    value, receipt = readbacks(tmp_path)
    mutation(receipt)
    with pytest.raises(ValueError):
        scene.check(tmp_path, receipt, value, 'a' * 64)


def test_readback_bytes_are_checked(tmp_path):
    value, receipt = readbacks(tmp_path)
    (tmp_path / receipt['outputs'][0]['file']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash'):
        scene.check(tmp_path, receipt, value, 'a' * 64)


def test_snapshot_survives_original_deletion(tmp_path):
    import shutil

    value = bundle(tmp_path / 'original')
    target = scene.snapshot(tmp_path / 'original/scene.json', tmp_path / 'copied')
    shutil.rmtree(tmp_path / 'original')
    assert scene.load(target) == value
    assert (
        scene.resident(
            value,
            {
                'shader_type': 'TBasePassPSFNoLightMapPolicy',
                'vertex_factory': 'FLocalVertexFactory',
                'permutation_id': 0,
            },
        )
        == 'a' * 40
    )
    with pytest.raises(ValueError):
        scene.resident(
            value, {'shader_type': 'TBasePassPSFNoLightMapPolicy', 'vertex_factory': 'Other', 'permutation_id': 0}
        )


@pytest.mark.parametrize(
    'mutation',
    [
        lambda v: v['cases'].append(copy.deepcopy(v['cases'][0])),
        lambda v: v['cases'][0].update(id='../escape'),
        lambda v: v['cases'][0].update(width=4096),
        lambda v: v['cases'][0].update(fov=float('nan')),
        lambda v: v['assets'][0].update(file='../escape.umap'),
        lambda v: v['assets'].append(copy.deepcopy(v['assets'][0])),
        lambda v: v['assets'].pop(0),
        lambda v: v['resident_shaders'].append(copy.deepcopy(v['resident_shaders'][0])),
        lambda v: v.update(warmup_frames=0),
        lambda v: v['comparison'].update(absolute=1),
    ],
)
def test_invalid_bundle_is_rejected(tmp_path, mutation):
    value = bundle(tmp_path)
    mutation(value)
    # Deliberately permit NaN to exercise the input decoder's rejection, not write_json's guard.
    (tmp_path / 'scene.json').write_text(json.dumps(value))
    with pytest.raises((ValueError, OSError)):
        scene.load(tmp_path / 'scene.json')


def test_dependencies_are_immutable(tmp_path):
    bundle(tmp_path)
    (tmp_path / 'material.uasset').write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash'):
        scene.load(tmp_path / 'scene.json')


def test_relative_tolerance_is_reference_based():
    assert scene.difference([100.0], [100.005], {'absolute': 0, 'relative': 0.0001})['failed_channels'] == 0
    assert scene.difference([0.0], [0.005], {'absolute': 0, 'relative': 0.0001})['failed_channels'] == 1


def test_uncreated_shader_is_inconclusive(tmp_path):
    value, receipt = readbacks(tmp_path)
    receipt['outputs'][0]['rhi_shader_created'] = False
    result = scene.check(tmp_path, receipt, value, 'a' * 64)
    assert scene.assessment_state(result) == 'inconclusive' and not result['passed']


def test_pipeline_identity_is_part_of_scene_target(tmp_path):
    value = bundle(tmp_path)
    value['resident_shaders'][0]['shader_pipeline'] = 'VelocityPipeline'
    with pytest.raises(ValueError):
        scene.resident(value, {'shader_type': 'TBasePassPSFNoLightMapPolicy', 'vertex_factory': 'FLocalVertexFactory'})
    assert (
        scene.resident(
            value,
            {
                'shader_type': 'TBasePassPSFNoLightMapPolicy',
                'vertex_factory': 'FLocalVertexFactory',
                'shader_pipeline': 'VelocityPipeline',
            },
        )
        == 'a' * 40
    )


def test_export_includes_observed_jobs_before_cleanup(tmp_path):
    import shutil

    root = tmp_path / 'original'
    value = bundle(root)
    (root / 'job.usf').write_text('shader source')
    write_json(
        root / 'material-capture.json',
        {
            'engine_version': value['engine_version'],
            'debug_dumps': [{'file': 'job.usf', 'origin': 'original audit path'}],
        },
    )
    exported = scene.export(root / 'scene.json', tmp_path / 'export')
    shutil.rmtree(root)
    assert scene.load(exported['scene']) == value and (tmp_path / 'export/job.usf').read_text() == 'shader source'
    for name, sha in json.loads((tmp_path / 'export/checksums.json').read_text()).items():
        assert digest(tmp_path / 'export' / name) == sha


def timed(root, baseline_us, candidate_us, *, rounds=2, samples=5, distinct=True):
    """Synthetic scene receipt with paired GPU timestamps; makes no real GPU claim."""
    value, receipt = readbacks(root)
    if distinct:
        write_json(root / 'inputs/candidate/compilation.json', {'output_hash': 'c' * 40})
        for row in receipt['outputs']:
            if row['phase'] == 'candidate':
                row['rhi_shader_hash'] = 'c' * 40
    value['timing'] = {'rounds': rounds, 'warmup': 2, 'samples': samples, 'min_gain': 0.03, 'max_cv': 0.1}
    write_json(root / 'scene/scene.json', value)
    receipt['scene_sha256'] = digest(root / 'scene/scene.json')
    receipt['benchmarked'] = True
    order = lambda i: ['baseline', 'candidate'] if i % 2 == 0 else ['candidate', 'baseline']
    receipt['timing'] = {
        'unit': 'microseconds',
        'rounds': rounds,
        'warmup': 2,
        'samples': samples,
        'd3d12_stable_power_state': 0,
        'cases': [
            {
                'id': c['id'],
                'rounds': [
                    {'order': order(i), 'baseline': [baseline_us] * samples, 'candidate': [candidate_us] * samples}
                    for i in range(rounds)
                ],
            }
            for c in value['cases']
        ],
    }
    return value, receipt


def test_scene_timing_is_recomputed_from_raw_samples(tmp_path):
    value, receipt = timed(tmp_path / 'fast', 1000.0, 800.0)
    benchmark = scene.check(tmp_path / 'fast', receipt, value, 'a' * 64)['benchmark']
    assert (
        benchmark['improved']
        and not benchmark['unstable']
        and abs(benchmark['cases']['front']['gain_fraction'] - 0.2) < 1e-9
    )
    value, receipt = timed(tmp_path / 'same', 1000.0, 1000.0)
    assert not scene.check(tmp_path / 'same', receipt, value, 'a' * 64)['benchmark']['improved']
    value, receipt = timed(tmp_path / 'identical', 1000.0, 800.0, distinct=False)
    identical = scene.check(tmp_path / 'identical', receipt, value, 'a' * 64)['benchmark']
    assert not identical['improved'] and identical['cases']['front']['binary_identical']


@pytest.mark.parametrize('mutation', ['order', 'count', 'negative', 'missing', 'unbenchmarked'])
def test_scene_timing_tampering_is_rejected(tmp_path, mutation):
    value, receipt = timed(tmp_path, 1000.0, 800.0)
    rounds = receipt['timing']['cases'][0]['rounds']
    if mutation == 'order':
        rounds[1]['order'] = ['baseline', 'candidate']
    if mutation == 'count':
        rounds[0]['candidate'] = rounds[0]['candidate'][:-1]
    if mutation == 'negative':
        rounds[0]['candidate'][0] = -1
    if mutation == 'missing':
        del receipt['timing']
    if mutation == 'unbenchmarked':
        receipt['benchmarked'] = False
    with pytest.raises(ValueError):
        scene.check(tmp_path, receipt, value, 'a' * 64)


@pytest.mark.parametrize(
    'plan,valid',
    [
        ({'rounds': 4, 'warmup': 8, 'samples': 31, 'stable_power_state': True}, True),
        ({'rounds': 1, 'warmup': 8, 'samples': 31}, False),
        ({'rounds': 4, 'warmup': 8, 'samples': 2}, False),
        ({'rounds': 4, 'warmup': 8}, False),
    ],
)
def test_scene_timing_plan_is_bounded(tmp_path, plan, valid):
    value = bundle(tmp_path)
    value['timing'] = plan
    write_json(tmp_path / 'scene.json', value)
    if valid:
        assert scene.load(tmp_path / 'scene.json')['timing'] == plan
    else:
        with pytest.raises(ValueError, match='Invalid Unreal scene'):
            scene.load(tmp_path / 'scene.json')
