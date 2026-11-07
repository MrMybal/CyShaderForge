"""Synthetic cooked Material evidence; these tests do not qualify physical hardware."""

import json
from pathlib import Path
import pytest
from cyshaderforge.project import write_json, digest
from cyshaderforge.unreal_android_scene import verify
from cyshaderforge.unreal_android_material import assess, ROLES
from test_unreal_android import scene_fixture


def fixture(root, *, wrong=False, visible=True, applied=True):
    request = {
        'schemaVersion': 1,
        'context_id': 'f' * 64,
        'engine_version': '5.5.4-test',
        'stage': 'pixel',
        'map': '/Game/Test/Scene',
        'material': '/Game/Test/Material.Material',
        'apk_sha256': '1' * 64,
        'xr': False,
        'channel_tolerance': 1,
        'probe_min_pixels': 16,
        'baseline': {'output_hash': 'a' * 40},
        'candidate': {'output_hash': 'b' * 40, 'artifact_sha256': 'd' * 64},
        'probe': {'output_hash': 'c' * 40, 'artifact_sha256': 'e' * 64},
    }
    for role in ROLES:
        folder = root / role
        rb = folder / 'readbacks'
        rb.mkdir(parents=True)
        raw = scene_fixture(rb)
        raw.update(
            engine_version=request['engine_version'],
            map=request['map'],
            residents=[{'material': request['material'], 'output_hash': 'a' * 40}],
        )
        replacement = role in ('candidate', 'probe')
        override = {
            'hooks_compiled': True,
            'requested': replacement,
            'loaded': replacement,
            'applied': int(replacement and applied),
        }
        if replacement:
            manifest = {
                'schemaVersion': 1,
                'engine_version': request['engine_version'],
                'context_id': request['context_id'],
                'original_output_hash': 'a' * 40,
                'stage': 'pixel',
                **request[role],
            }
            write_json(folder / 'runtime-override.json', manifest)
            override.update(
                {
                    k: manifest[k]
                    for k in ('context_id', 'original_output_hash', 'stage', 'output_hash', 'artifact_sha256')
                },
                request_sha256=digest(folder / 'runtime-override.json'),
            )
        raw['runtime_override'] = override
        if (role == 'probe' and visible) or (role == 'candidate' and wrong):
            for output in raw['outputs']:
                file = rb / output['file']
                data = bytearray(file.read_bytes())
                for index in range(0, len(data), 4):
                    data[index] += 20
                file.write_bytes(data)
        write_json(rb / 'scene-readbacks.json', raw)
        result = verify(rb)
        result.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
        write_json(folder / 'android-proof.json', result)
    return request


@pytest.mark.parametrize('wrong', [False, True])
def test_correct_and_wrong_outputs_need_exercised_stable_shader(tmp_path, wrong):
    request = fixture(tmp_path, wrong=wrong)
    result = assess(tmp_path, request)
    assert result['shader_exercised'] and result['stable'] and result['resident_hash_matched']
    assert result['passed'] == (not wrong)
    assert result['state'] == ('rejected_outputs' if wrong else 'passed')
    assert result['gain_claim'] is None and result['benchmarked'] is False


@pytest.mark.parametrize('visible,applied', [(False, True), (True, False), (False, False)])
def test_unobserved_probe_or_unapplied_shader_stays_inconclusive(tmp_path, visible, applied):
    request = fixture(tmp_path, visible=visible, applied=applied)
    result = assess(tmp_path, request)
    assert result['state'] == 'inconclusive' and not result['shader_exercised'] and not result['passed']


def test_missing_selected_material_residency_is_not_coverage(tmp_path):
    request = fixture(tmp_path)
    request['material'] = '/Game/Other.Material'
    result = assess(tmp_path, request)
    assert result['state'] == 'inconclusive' and not result['resident_hash_matched']


@pytest.mark.parametrize('change', ['hardware', 'apk', 'native_hash', 'artifact', 'request', 'readback'])
def test_changed_evidence_cannot_be_accepted(tmp_path, change):
    request = fixture(tmp_path)
    folder = tmp_path / 'candidate'
    p = folder / 'android-proof.json'
    value = json.loads(p.read_text())
    if change == 'hardware':
        value['android']['firmware'] = 'other'
    if change == 'apk':
        value['apk']['apk_sha256'] = '0' * 64
    if change in ('native_hash', 'artifact'):
        key = 'output_hash' if change == 'native_hash' else 'artifact_sha256'
        value['runtime_override'][key] = '0' * len(value['runtime_override'][key])
        native = folder / 'readbacks/scene-readbacks.json'
        raw = json.loads(native.read_text())
        raw['runtime_override'] = value['runtime_override']
        write_json(native, raw)
    if change == 'request':
        (folder / 'runtime-override.json').write_text('{}')
    if change == 'readback':
        (folder / 'readbacks/reference-0.bgra8').write_bytes(bytes(256))
    write_json(p, value)
    with pytest.raises(ValueError):
        assess(tmp_path, request)


def test_unstable_restored_reference_never_becomes_wrong_candidate_rejection(tmp_path):
    request = fixture(tmp_path, wrong=True)
    folder = tmp_path / 'restored'
    for output in json.loads((folder / 'readbacks/scene-readbacks.json').read_text())['outputs']:
        file = folder / 'readbacks' / output['file']
        data = bytearray(file.read_bytes())
        data[0] += 8
        file.write_bytes(data)
    checked = verify(folder / 'readbacks')
    checked.update(android={'firmware': 'synthetic'}, apk={'apk_sha256': request['apk_sha256']})
    write_json(folder / 'android-proof.json', checked)
    result = assess(tmp_path, request)
    assert result['state'] == 'inconclusive' and not result['stable']


@pytest.mark.parametrize('profile', ['missing', 'untracked', 'ldr'])
def test_post_process_requires_declared_hdr_before_any_device_trial(tmp_path, monkeypatch, profile):
    from cyshaderforge import unreal, unreal_android
    from cyshaderforge.unreal_android_material import validate as validate_material
    from cyshaderforge.unreal_android_scene_plan import load
    from cyshaderforge.project import ROOT
    from test_unreal import capture
    from test_runtime import Context

    source = capture(tmp_path, 'material', 'pixel')
    value = unreal.load_capture(source)
    value['selection'].update(shader_type='FPostProcessMaterialPS', shader_format='SF_VULKAN_ES31_ANDROID')
    write_json(source / 'capture.json', value)
    context = Context(tmp_path / 'job')
    root = unreal.create(context, source)['experiment']
    monkeypatch.setattr(unreal_android, 'inspect_apk', lambda file: {'apk_sha256': 'a' * 64})
    camera = None if profile == 'missing' else load(ROOT / 'examples/unreal/android-scene-plan.v1.json')
    if profile == 'ldr':
        camera['rendering'] = {'mobile_hdr': False, 'post_processing': True, 'tone_mapper': True}

    def no_device():
        raise AssertionError('Device worker must not initialize before HDR preflight')

    with pytest.raises(ValueError, match='requires an explicit camera plan'):
        validate_material(
            context, root, None, 'probe', 'fake.apk', '/Game/Scene', '/Game/M.M', no_device, scene_plan=camera
        )
    assert unreal.prepare(root)['prompt']['android_scene_workload']['post_process_profile']['requires'].startswith(
        'Explicit'
    )
