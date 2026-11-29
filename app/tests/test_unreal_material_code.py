"""Material code replacements: key normalization, install and the C++ twin's literals."""

import json
from pathlib import Path

import pytest
from cyshaderforge import unreal_material_code as code

CPP = (
    Path(__file__).resolve().parents[2]
    / 'integrations/unreal/CyShaderForge/Source/CyShaderForge/Private/CyShaderForgeRules.cpp'
)


def shader(line_a='#line 10 "/Engine/Generated/Material.ush"', body='\tmin16float3 Local1 = Local0 * 2;'):
    return (
        'float3 Helper() { return 0; }\n'
        'void CalcPixelMaterialInputs(in out FMaterialPixelParameters Parameters, in out FPixelMaterialInputs PixelMaterialInputs)\n{\n'
        f'{line_a}\n_Pragma("dxc diagnostic push")\n'
        f'\tmin16float3 Local0 = Parameters.TexCoords[0].xyx;   \n\n{body}\n'
        '\tPixelMaterialInputs.BaseColor = Local1;\n}\nvoid Main() {}\n'
    )


def test_key_ignores_line_directives_blank_lines_and_trailing_spaces():
    assert code.key(shader()) == code.key(shader(line_a='#line 4321 "/Engine/Generated/Material.ush"'))
    assert code.key(shader()) != code.key(shader(body='\tmin16float3 Local1 = Local0 * 3;'))


def test_install_and_apply_replace_only_the_material_function(tmp_path):
    original = shader()
    transformed = original.replace('Local0 * 2', 'Local0 + Local0')
    manifest = code.install(
        tmp_path,
        'SF_VULKAN_ES31_ANDROID',
        [{'original': original, 'transformed': transformed, 'materials': ['M_Test']}],
    )
    row = json.loads(manifest.read_text(encoding='utf-8'))['replacements'][0]
    assert row['key'] == code.key(original) and row['materials'] == ['M_Test']
    other_permutation = shader(line_a='#line 99 "/Engine/Generated/Material.ush"')
    out, applied = code.apply(other_permutation, manifest)
    assert applied == row['key']
    assert 'Local0 + Local0' in out and out.startswith('float3 Helper()') and out.endswith('void Main() {}\n')
    assert '#line' not in out[out.index('void CalcPixelMaterialInputs(') : out.index('void Main()')]
    assert code.apply(shader(body='\tmin16float3 Local1 = 7;'), manifest) == (
        shader(body='\tmin16float3 Local1 = 7;'),
        None,
    )


def test_install_refuses_an_unchanged_function(tmp_path):
    with pytest.raises(ValueError):
        code.install(tmp_path, 'SF_VULKAN_ES31_ANDROID', [{'original': shader(), 'transformed': shader()}])


def test_checkout_line_endings_preserve_a_verified_replacement(tmp_path):
    original = shader()
    manifest = code.install(
        tmp_path, 'SF_VULKAN_ES31_ANDROID',
        [{'original': original, 'transformed': original.replace('Local0 * 2', 'Local0 + Local0')}],
    )
    row = json.loads(manifest.read_text(encoding='utf-8'))['replacements'][0]
    file = manifest.parent / row['file']
    body = file.read_bytes().replace(b'\n', b'\r\n')
    expected = code.apply(original, manifest)
    file.write_bytes(body)
    assert code.apply(original, manifest) == expected
    file.write_bytes(body.replace(b'Local0 + Local0', b'Local0 + 1000'))
    with pytest.raises(ValueError, match='replacement hash mismatch'):
        code.apply(original, manifest)


def test_ambiguous_definitions_are_refused():
    with pytest.raises(ValueError):
        code.find_function(shader() + shader())


def test_cpp_twin_literals():
    cpp = CPP.read_text(encoding='utf-8')
    for literal in ('void CalcPixelMaterialInputs(', '#line', '_Pragma', 'TrimEndInline', 'TrimStart'):
        assert literal in cpp, literal
