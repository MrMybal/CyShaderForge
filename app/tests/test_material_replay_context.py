import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    'material_replay_adapter', Path(__file__).resolve().parents[1] / 'scripts/prepare_unreal_material_replay.py'
)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


@pytest.mark.parametrize(
    'text,expected',
    [
        ('// #define MATERIAL_LWC_ENABLED 0\n', False),
        ('#define MATERIAL_LWC_ENABLED 1\n', True),
        ('// #define OTHER_FLAG 1\n', None),
        ('// #define MATERIAL_LWC_ENABLED 0\n// #define MATERIAL_LWC_ENABLED 0\n', False),
    ],
)
def test_capture_setting_is_explicit_and_never_guessed(tmp_path, text, expected):
    capture = tmp_path / 'capture.json'
    capture.write_text('{}')
    (tmp_path / 'defines.txt').write_text(text)
    context = adapter.captured_compile_context(
        capture,
        {
            'context_id': 'verified-context',
            'files': {'source.hlsl': 'source-hash'},
            'source': 'source.hlsl',
            'compiler_context': {'shader_format': 'SF_VULKAN_ES31_ANDROID'},
        },
    )
    assert context['material_lwc_enabled'] is expected
    assert context['shader_format'] == 'SF_VULKAN_ES31_ANDROID'
    assert context['native_source_sha256'] == 'source-hash'
    assert len(context['defines_sha256']) == 64


def test_conflicting_lwc_settings_are_rejected(tmp_path):
    capture = tmp_path / 'capture.json'
    capture.write_text('{}')
    (tmp_path / 'defines.txt').write_text('// #define MATERIAL_LWC_ENABLED 0\n// #define MATERIAL_LWC_ENABLED 1\n')
    with pytest.raises(ValueError, match='Conflicting'):
        adapter.captured_compile_context(capture, {})
