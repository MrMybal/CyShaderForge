"""UI render contracts and oracle coverage; synthetic pixels, no GPU claim."""

import copy
import json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator
from cyshaderforge import unreal_scene as scene
from cyshaderforge.project import ROOT, write_json
from test_unreal_scene import bundle, readbacks, change


def ui(value):
    value['rendering'] = {'capture_source': 'ui_material'}
    value['cases'] = [
        {k: v for k, v in row.items() if k in ('id', 'width', 'height')} | {'tint': [1, 0.5, 0.25, 1]}
        for row in value['cases']
    ]
    return value


def test_ui_plan_and_bundle(tmp_path):
    value = ui(bundle(tmp_path))
    write_json(tmp_path / 'scene.json', value)
    assert scene.load(tmp_path / 'scene.json') == value
    example = json.loads((ROOT / 'examples/unreal/ui-material-scene-plan.v1.json').read_text())
    assert not list(Draft202012Validator(scene.plan_schema()).iter_errors(example))


def test_material_only_snapshot_export_and_profile(tmp_path):
    from cyshaderforge.project import digest

    value, receipt = readbacks(tmp_path)
    ui(value)
    value['map'] = ''
    value['rendering']['material_only'] = True
    value['assets'] = [r for r in value['assets'] if r['extension'] != '.umap']
    write_json(tmp_path / 'scene/scene.json', value)
    assert scene.load(tmp_path / 'scene/scene.json') == value
    exported = scene.export(tmp_path / 'scene/scene.json', tmp_path / 'export')
    assert scene.load(exported['scene']) == value
    assert not (tmp_path / 'export/map.umap').exists()
    receipt.update(
        scene_sha256=digest(tmp_path / 'scene/scene.json'),
        rendering=value['rendering'],
        ui_profile=scene.ui_profile(value),
    )
    assert receipt['ui_profile']['material_only'] and not receipt['ui_profile']['target_map_loaded']
    assert scene.check(tmp_path, receipt, value, 'a' * 64)['passed']
    receipt['ui_profile'] = copy.deepcopy(scene.UI_PROFILE)
    with pytest.raises(ValueError, match='profile'):
        scene.check(tmp_path, receipt, value, 'a' * 64)
    example = json.loads((ROOT / 'examples/unreal/ui-material-only-plan.v1.json').read_text())
    assert not list(Draft202012Validator(scene.plan_schema()).iter_errors(example))


@pytest.mark.parametrize('failure', ['map-present', 'missing-mode', 'world-profile', 'missing-source', 'false-mode'])
def test_material_only_requires_explicit_ui_scope(tmp_path, failure):
    value = ui(bundle(tmp_path))
    value['map'] = ''
    value['rendering']['material_only'] = True
    if failure == 'map-present':
        value['map'] = '/Game/Test/Scene'
    elif failure == 'missing-mode':
        value['rendering'].pop('material_only')
    elif failure == 'world-profile':
        value['rendering']['capture_source'] = 'scene_color_hdr'
        for row in value['cases']:
            row.pop('tint')
            row.update(location=[0, 0, 0], rotation=[0, 0, 0], fov=60)
    elif failure == 'missing-source':
        value['rendering'].pop('capture_source')
    elif failure == 'false-mode':
        value['rendering']['material_only'] = False
    write_json(tmp_path / 'scene.json', value)
    with pytest.raises(ValueError, match='Invalid Unreal scene'):
        scene.load(tmp_path / 'scene.json')


def test_font_and_package_names_with_hyphens_are_valid(tmp_path):
    value = ui(bundle(tmp_path))
    row = value['assets'][1]
    row['package'] = '/Game/UI/Roboto-Bold'
    value['material'] = row['package']
    write_json(tmp_path / 'scene.json', value)
    assert scene.load(tmp_path / 'scene.json')['material'] == '/Game/UI/Roboto-Bold'


def test_sdk_capture_can_target_a_vulkan_sm5_only_worker(tmp_path, monkeypatch):
    from cyshaderforge.process_worker import ProcessWorker
    from cyshaderforge.tool import create_runtime
    from test_runtime import wait

    value = ui(bundle(tmp_path / 'input'))
    for key in ('kind', 'engine_version', 'assets', 'resident_shaders'):
        value.pop(key)
    requests = []

    def capture(worker, context, request):
        requests.append(request)
        if request['feature_level'] != 'sm5':
            raise ValueError('Synthetic worker supports Vulkan SM5 only')
        bundle(Path(request['destination']))
        return {'ok': True, 'result': {'feature_level': 'sm5'}, 'log': 'synthetic'}

    monkeypatch.setattr(ProcessWorker, 'run', capture)
    with create_runtime(tmp_path / 'runtime', memory_dir=tmp_path / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('SM5 capture regression')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        parameters = {
            'plan': value,
            'backend': 'vulkan',
            'feature_level': 'sm5',
            'engine_root': 'synthetic',
            'host_project': 'synthetic',
            'destination': str(tmp_path / 'captured'),
        }
        job = wait(runtime, actor, runtime.submit(actor, session, 'unreal_scene_capture', parameters))
        assert job['state'] == 'Completed', job.get('error')
        assert job['outputs']['metadata']['feature_level'] == 'sm5' and len(requests) == 1
        job = wait(
            runtime,
            actor,
            runtime.submit(
                actor,
                session,
                'unreal_scene_capture',
                {**parameters, 'backend': 'd3d12', 'destination': str(tmp_path / 'invalid')},
            ),
        )
        assert job['state'] == 'Failed' and len(requests) == 1


@pytest.mark.parametrize('failure', [None, 'acknowledgement', 'mixed-times'])
def test_declared_game_time_is_verified(tmp_path, failure):
    from cyshaderforge.project import digest

    value, receipt = readbacks(tmp_path)
    ui(value)
    for case in value['cases']:
        case['time_seconds'] = 3.5
    for row in receipt['outputs']:
        row['game_time_seconds'] = 3.5
    receipt.update(rendering=value['rendering'], ui_profile=copy.deepcopy(scene.UI_TIMED_PROFILE))
    if failure == 'mixed-times':
        value['cases'][0].pop('time_seconds')
        write_json(tmp_path / 'scene/scene.json', value)
        with pytest.raises(ValueError):
            scene.load(tmp_path / 'scene/scene.json')
        return
    write_json(tmp_path / 'scene/scene.json', value)
    receipt['scene_sha256'] = digest(tmp_path / 'scene/scene.json')
    if failure == 'acknowledgement':
        receipt['outputs'][0]['game_time_seconds'] = 7
        with pytest.raises(ValueError, match='time acknowledgement'):
            scene.check(tmp_path, receipt, value, 'a' * 64)
    else:
        assert scene.check(tmp_path, receipt, value, 'a' * 64)['passed']


@pytest.mark.parametrize(
    'missing',
    [['/Game/Optional/Missing'], ['/Game/Test/Scene'], ['/Game/Test/Material'], ['/Game/Missing', '/game/missing']],
)
def test_missing_soft_dependencies_never_replace_required_assets(tmp_path, missing):
    value = ui(bundle(tmp_path))
    value['unresolved_soft_packages'] = missing
    write_json(tmp_path / 'scene.json', value)
    if missing == ['/Game/Optional/Missing']:
        assert scene.load(tmp_path / 'scene.json')['unresolved_soft_packages'] == missing
    else:
        with pytest.raises(ValueError, match='soft package'):
            scene.load(tmp_path / 'scene.json')
    plan = json.loads((ROOT / 'examples/unreal/ui-material-scene-plan.v1.json').read_text())
    plan['unresolved_soft_packages'] = missing
    assert list(Draft202012Validator(scene.plan_schema()).iter_errors(plan))


@pytest.mark.parametrize(
    'mutation',
    [
        lambda v: v['cases'][0].pop('tint'),
        lambda v: v['cases'][0].update(tint=[1, 1, 1]),
        lambda v: v['cases'][0].update(tint=[1, 1, 1, 1.1]),
        lambda v: v['cases'][0].update(location=[0, 0, 0]),
        lambda v: v.update(material=''),
        lambda v: v['rendering'].update(post_processing=True),
        lambda v: v['rendering'].update(nanite=True),
        lambda v: v['rendering'].update(tone_mapper=True),
        lambda v: v['rendering'].pop('capture_source'),
    ],
)
def test_ui_incompatible_plan_rejected(tmp_path, mutation):
    value = ui(bundle(tmp_path))
    mutation(value)
    write_json(tmp_path / 'scene.json', value)
    with pytest.raises(ValueError):
        scene.load(tmp_path / 'scene.json')


@pytest.mark.parametrize('failure', [None, 'candidate', 'repeat', 'probe', 'profile'])
def test_ui_readbacks_require_stability_coverage_and_profile(tmp_path, failure):
    value, receipt = readbacks(tmp_path)
    ui(value)
    write_json(tmp_path / 'scene/scene.json', value)
    from cyshaderforge.project import digest

    receipt.update(
        scene_sha256=digest(tmp_path / 'scene/scene.json'),
        rendering=value['rendering'],
        ui_profile=copy.deepcopy(scene.UI_PROFILE),
    )
    if failure == 'profile':
        receipt['ui_profile']['gamma_correction'] = True
        with pytest.raises(ValueError, match='profile'):
            scene.check(tmp_path, receipt, value, 'a' * 64)
        return
    if failure:
        change(tmp_path, receipt, failure, 'side', 0, 0.25 if failure == 'probe' else 0.9)
    result = scene.check(tmp_path, receipt, value, 'a' * 64)
    assert result['passed'] == (failure is None)
    assert result['cases'][0]['tint'] == [1, 0.5, 0.25, 1]
