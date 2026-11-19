import json
from pathlib import Path
import pytest
from cyshaderforge.unreal_asset_audit import load_plan


def plan(tmp_path, value, action='InspectAssets'):
    file = tmp_path / 'plan.json'
    file.write_text(json.dumps(value), encoding='utf-8')
    return load_plan(file, action)


def test_inspect_meshes_and_saved_worlds(tmp_path):
    value = {'schemaVersion': 1, 'assets': ['/Game/Characters/Hero.Hero'], 'maps': ['/LevelPlugin/Maps/Scene']}
    assert plan(tmp_path, value) == value


@pytest.mark.parametrize(
    'value',
    [
        {'schemaVersion': 1},
        {'schemaVersion': 1, 'assets': ['/Game/A.A', '/Game/A.A']},
        {'schemaVersion': 1, 'assets': ['/Game/../Config']},
        {'schemaVersion': 1, 'maps': ['/Game//Scene']},
        {'schemaVersion': 1, 'assets': [3]},
        {'schemaVersion': 1, 'assets': ['/Game/A.A'], 'save_packages': True},
        {'schemaVersion': 1, 'maps': [f'/Game/M{i}' for i in range(33)]},
    ],
)
def test_refuse_ambiguous_or_invalid_inspection(tmp_path, value):
    with pytest.raises(ValueError):
        plan(tmp_path, value)


def test_capture_requires_explicit_target_and_format(tmp_path):
    value = {
        'schemaVersion': 1,
        'materials': ['/Game/Materials/MI_Character.MI_Character'],
        'target_platform': 'Android_ASTC',
        'shader_format': 'SF_VULKAN_ES31_ANDROID',
    }
    assert plan(tmp_path, value, 'CaptureMaterialTarget') == value
    for field in ('target_platform', 'shader_format'):
        with pytest.raises(ValueError):
            plan(tmp_path, {k: v for k, v in value.items() if k != field}, 'CaptureMaterialTarget')


@pytest.mark.parametrize(
    'field,value',
    [
        ('shader_filter', ''),
        ('shader_filter', 'BasePass" -exec=Quit'),
        ('target_platform', 'Android ASTC'),
        ('shader_format', '../SF_VULKAN'),
    ],
)
def test_capture_refuses_unbounded_filters_and_command_fragments(tmp_path, field, value):
    request = {
        'schemaVersion': 1,
        'materials': ['/Game/M.M'],
        'target_platform': 'Android_ASTC',
        'shader_format': 'SF_VULKAN_ES31_ANDROID',
        field: value,
    }
    with pytest.raises(ValueError):
        plan(tmp_path, request, 'CaptureMaterialTarget')


def test_sdk_manifest_exposes_both_actions():
    manifest = json.loads((Path(__file__).parents[1] / 'cyshaderforge/operations.json').read_text())
    operation = next(row for row in manifest['operations'] if row['id'] == 'unreal_capture')
    assert {'assets', 'material_target'} <= set(operation['inputSchema']['properties']['kind']['enum'])
