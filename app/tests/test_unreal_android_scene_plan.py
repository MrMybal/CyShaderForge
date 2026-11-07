"""Camera request identity, complete case coverage and legacy proof compatibility."""

import json
import pytest
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.unreal_android_scene_plan import load, validate
from cyshaderforge.unreal_android_scene import verify
from cyshaderforge.unreal_android_material import assess, ROLES
from test_unreal_android_material import fixture


def plan():
    return load(ROOT / 'examples/unreal/android-scene-plan.v1.json')


@pytest.mark.parametrize('change', ['duplicate', 'extent', 'nan', 'rotation', 'field', 'budget'])
def test_camera_plan_refuses_ambiguous_or_unbounded_input(change):
    value = plan()
    if change == 'duplicate':
        value['cases'][1]['id'] = value['cases'][0]['id'].upper()
    if change == 'extent':
        value['cases'][0]['width'] = True
    if change == 'nan':
        value['cases'][0]['location'][0] = float('nan')
    if change == 'rotation':
        value['cases'][0]['rotation'][0] = 361
    if change == 'field':
        value['cases'][0]['untracked_setting'] = 1
    if change == 'budget':
        for row in value['cases']:
            row.update(width=1024, height=1024)
    with pytest.raises(ValueError):
        validate(value)


def planned_fixture(root, wrong=False, rendering=None, camera_plan=None):
    request = fixture(root)
    request['scene_plan'] = camera_plan if camera_plan is not None else plan()
    if rendering is not None:
        request['scene_plan']['rendering'] = rendering
    rendering = request['scene_plan'].get('rendering')
    for role in ROLES:
        folder = root / role
        rb = folder / 'readbacks'
        raw = json.loads((rb / 'scene-readbacks.json').read_text())
        write_json(folder / 'scene-plan.json', request['scene_plan'])
        raw.update(scene_plan=request['scene_plan'], scene_plan_sha256=digest(folder / 'scene-plan.json'), outputs=[])
        if rendering is not None:
            raw['rendering_configuration'] = {
                **rendering,
                'capture_source': 'final_color_ldr',
                'mobile_shading_path': 0,
                'mobile_multiview': 0,
                'feature_level': 1,
            }
            if 'backbuffer_dither_bits' in rendering:
                raw['rendering_configuration']['backbuffer_dither_bits'] = int(rendering['backbuffer_dither_bits'])
        for phase in ('reference', 'repeat'):
            for index, case in enumerate(request['scene_plan']['cases']):
                name = f'{phase}-plan-{index}.bgra8'
                data = bytes([20, 30, 40, 255, 100, 90, 80, 255]) * (case['width'] * case['height'] // 2)
                if role == 'probe' or (role == 'candidate' and wrong):
                    data = bytearray(data)
                    for i in range(0, len(data), 4):
                        data[i] += 20
                (rb / name).write_bytes(data)
                raw['outputs'].append(
                    {
                        'id': case['id'],
                        'phase': phase,
                        'view': index,
                        'width': case['width'],
                        'height': case['height'],
                        'file': name,
                        'saved': True,
                        'samples_us': [100.0] * 7,
                    }
                )
                if 'temporal_frame_index' in case:
                    frame = int(case['temporal_frame_index'])
                    raw['outputs'][-1]['temporal_replay'] = {
                        'frame_index': frame,
                        'output_frame_index': frame,
                        'view_setups': 10,
                    }
        write_json(rb / 'scene-readbacks.json', raw)
        checked = verify(rb, expected_plan=request['scene_plan'])
        checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
        write_json(folder / 'android-proof.json', checked)
    return request


@pytest.mark.parametrize('wrong', [False, True])
def test_custom_camera_cases_have_independent_candidate_and_probe_coverage(tmp_path, wrong):
    request = planned_fixture(tmp_path, wrong)
    result = assess(tmp_path, request)
    assert result['state'] == ('rejected_outputs' if wrong else 'passed')
    assert [c['id'] for c in result['cases']] == [c['id'] for c in request['scene_plan']['cases']]
    assert result['scene_context']['scene_plan_sha256'] == digest(tmp_path / 'baseline/scene-plan.json')
    assert result['benchmarked'] is False and result['gain_claim'] is None


@pytest.mark.parametrize('change', ['camera', 'source_file', 'extent', 'case_id', 'missing_case'])
def test_native_plan_cannot_drift_from_the_requested_cameras(tmp_path, change):
    request = planned_fixture(tmp_path)
    rb = tmp_path / 'candidate/readbacks'
    file = rb / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    if change == 'camera':
        raw['scene_plan']['cases'][0]['location'][0] += 1
    if change == 'source_file':
        (rb.parent / 'scene-plan.json').write_text('{}')
    if change == 'extent':
        raw['outputs'][0]['width'] += 1
    if change == 'case_id':
        raw['outputs'][0]['id'] = 'other-camera'
    if change == 'missing_case':
        raw['outputs'].pop()
    write_json(file, raw)
    with pytest.raises(ValueError):
        verify(rb, expected_plan=request['scene_plan'])


def test_one_unobserved_case_prevents_global_acceptance(tmp_path):
    request = planned_fixture(tmp_path)
    folder = tmp_path / 'probe'
    raw = json.loads((folder / 'readbacks/scene-readbacks.json').read_text())
    for row in raw['outputs']:
        if row['view'] != 3:
            continue
        reference = tmp_path / 'baseline/readbacks' / row['file']
        (folder / 'readbacks' / row['file']).write_bytes(reference.read_bytes())
    checked = verify(folder / 'readbacks')
    checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
    write_json(folder / 'android-proof.json', checked)
    result = assess(tmp_path, request)
    assert result['state'] == 'inconclusive' and not result['cases'][-1]['shader_exercised']


@pytest.mark.parametrize('key', ['mobile_hdr', 'post_processing', 'tone_mapper'])
def test_explicit_render_settings_are_independently_required(tmp_path, key):
    request = planned_fixture(tmp_path, rendering={'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True})
    result = assess(tmp_path, request)
    assert result['passed'] and result['scene_context']['rendering_configuration']['mobile_hdr']
    folder = tmp_path / 'candidate/readbacks'
    path = folder / 'scene-readbacks.json'
    raw = json.loads(path.read_text())
    raw['rendering_configuration'][key] = False
    write_json(path, raw)
    with pytest.raises(ValueError, match='renderer configuration'):
        verify(folder, expected_plan=request['scene_plan'])


def test_an_older_harness_cannot_ignore_requested_render_settings(tmp_path):
    request = planned_fixture(tmp_path, rendering={'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True})
    folder = tmp_path / 'candidate/readbacks'
    file = folder / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    raw.pop('rendering_configuration')
    write_json(file, raw)
    with pytest.raises(ValueError, match='renderer configuration'):
        verify(folder, expected_plan=request['scene_plan'])


def test_rendering_metadata_drift_between_roles_is_rejected(tmp_path):
    request = planned_fixture(tmp_path, rendering={'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True})
    folder = tmp_path / 'candidate'
    file = folder / 'readbacks/scene-readbacks.json'
    raw = json.loads(file.read_text())
    raw['rendering_configuration']['mobile_shading_path'] = 1
    write_json(file, raw)
    checked = verify(folder / 'readbacks')
    checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
    write_json(folder / 'android-proof.json', checked)
    with pytest.raises(ValueError, match='hardware, content or resident'):
        assess(tmp_path, request)


@pytest.mark.parametrize('bits', [-1, 33, True, 1.5, '32', float('nan')])
def test_dither_override_is_a_bounded_integer(bits):
    value = load(ROOT / 'examples/unreal/android-post-process-tonemapper-plan.v1.json')
    value['rendering']['backbuffer_dither_bits'] = bits
    with pytest.raises(ValueError):
        validate(value)


@pytest.mark.parametrize('bits', [0, 8, 32, 32.0])
def test_requested_dither_is_retained_in_scene_configuration(tmp_path, bits):
    rendering = {'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True, 'backbuffer_dither_bits': bits}
    request = planned_fixture(tmp_path, rendering=rendering)
    # A JSON integer such as 32.0 is permitted; the native receipt is an integer.
    for role in ROLES:
        folder = tmp_path / role
        file = folder / 'readbacks/scene-readbacks.json'
        raw = json.loads(file.read_text())
        raw['rendering_configuration']['backbuffer_dither_bits'] = int(bits)
        write_json(file, raw)
        checked = verify(folder / 'readbacks', expected_plan=request['scene_plan'])
        checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
        write_json(folder / 'android-proof.json', checked)
    result = assess(tmp_path, request)
    assert result['passed'] and result['scene_context']['rendering_configuration']['backbuffer_dither_bits'] == bits


@pytest.mark.parametrize('actual', [None, 16, True, 32.0])
def test_requested_dither_cannot_be_ignored_or_misreported(tmp_path, actual):
    request = planned_fixture(
        tmp_path,
        rendering={'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True, 'backbuffer_dither_bits': 32},
    )
    folder = tmp_path / 'candidate/readbacks'
    file = folder / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    if actual is None:
        raw['rendering_configuration'].pop('backbuffer_dither_bits')
    else:
        raw['rendering_configuration']['backbuffer_dither_bits'] = actual
    write_json(file, raw)
    with pytest.raises(ValueError, match='renderer configuration'):
        verify(folder, expected_plan=request['scene_plan'])


def temporal_plan():
    return load(ROOT / 'examples/unreal/android-post-process-temporal-plan.v1.json')


@pytest.mark.parametrize('index', [-1, 65536, True, 1.5, '3', float('nan')])
def test_temporal_index_is_a_bounded_integer(index):
    value = temporal_plan()
    value['cases'][0]['temporal_frame_index'] = index
    with pytest.raises(ValueError):
        validate(value)


@pytest.mark.parametrize('wrong', [False, True])
def test_multiple_declared_temporal_indices_need_independent_coverage(tmp_path, wrong):
    request = planned_fixture(tmp_path, wrong=wrong, camera_plan=temporal_plan())
    result = assess(tmp_path, request)
    assert result['state'] == ('rejected_outputs' if wrong else 'passed')
    assert [c['temporal_frame_index'] for c in result['cases']] == [0] * 4 + [3] * 4
    assert len(result['cases']) == 8 and result['scene_context']['scene_plan_sha256'] == digest(
        tmp_path / 'baseline/scene-plan.json'
    )
    assert result['gain_claim'] is None


@pytest.mark.parametrize('change', ['missing', 'frame', 'output', 'count', 'boolean', 'malformed'])
def test_native_capture_must_acknowledge_the_temporal_overrides(tmp_path, change):
    request = planned_fixture(tmp_path, camera_plan=temporal_plan())
    folder = tmp_path / 'candidate/readbacks'
    file = folder / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    row = raw['outputs'][0]
    if change == 'missing':
        row.pop('temporal_replay')
    if change == 'frame':
        row['temporal_replay']['frame_index'] = 1
    if change == 'output':
        row['temporal_replay']['output_frame_index'] = 3
    if change == 'count':
        row['temporal_replay']['view_setups'] = 9
    if change == 'boolean':
        row['temporal_replay']['frame_index'] = False
    if change == 'malformed':
        row['temporal_replay'] = None
    write_json(file, raw)
    with pytest.raises(ValueError, match='temporal replay'):
        verify(folder, expected_plan=request['scene_plan'])


def test_unrequested_temporal_override_is_rejected(tmp_path):
    request = planned_fixture(tmp_path)
    folder = tmp_path / 'candidate/readbacks'
    file = folder / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    raw['outputs'][0]['temporal_replay'] = {'frame_index': 0, 'output_frame_index': 0, 'view_setups': 10}
    write_json(file, raw)
    with pytest.raises(ValueError, match='Unrequested temporal replay'):
        verify(folder, expected_plan=request['scene_plan'])


@pytest.mark.parametrize('temporal', [False, True])
def test_complete_plan_warmup_is_retained_with_the_rendering_context(tmp_path, temporal):
    request = planned_fixture(
        tmp_path,
        camera_plan=temporal_plan() if temporal else None,
        rendering={'mobile_hdr': True, 'post_processing': True, 'tone_mapper': True},
    )
    policy = {
        'plan_warmup_cycles': 1,
        'plan_warmup_captures': 10 * len(request['scene_plan']['cases']),
        'per_case_warmup': 3,
        'per_case_repetitions': 7,
    }
    for role in ROLES:
        folder = tmp_path / role
        file = folder / 'readbacks/scene-readbacks.json'
        raw = json.loads(file.read_text())
        raw['rendering_configuration']['capture_policy'] = policy
        write_json(file, raw)
        checked = verify(folder / 'readbacks', expected_plan=request['scene_plan'])
        checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
        write_json(folder / 'android-proof.json', checked)
    assert assess(tmp_path, request)['scene_context']['rendering_configuration']['capture_policy'] == policy


@pytest.mark.parametrize('change', ['missing_count', 'short', 'cycles', 'boolean', 'malformed'])
def test_capture_policy_cannot_claim_incomplete_warmup(tmp_path, change):
    request = planned_fixture(tmp_path, camera_plan=temporal_plan())
    folder = tmp_path / 'candidate/readbacks'
    file = folder / 'scene-readbacks.json'
    raw = json.loads(file.read_text())
    policy = {'plan_warmup_cycles': 1, 'plan_warmup_captures': 80, 'per_case_warmup': 3, 'per_case_repetitions': 7}
    if change == 'missing_count':
        policy.pop('plan_warmup_captures')
    if change == 'short':
        policy['plan_warmup_captures'] = 70
    if change == 'cycles':
        policy['plan_warmup_cycles'] = 0
    if change == 'boolean':
        policy['per_case_repetitions'] = True
    if change == 'malformed':
        policy = None
    raw['rendering_configuration']['capture_policy'] = policy
    write_json(file, raw)
    with pytest.raises(ValueError, match='warmup policy'):
        verify(folder, expected_plan=request['scene_plan'])
