"""Platform rules: the reference rewrite and its C++ twin take the same decisions."""

import re
from pathlib import Path

from cyshaderforge import unreal_rules

CPP = (
    Path(__file__).resolve().parents[2]
    / 'integrations/unreal/CyShaderForge/Source/CyShaderForge/Private/CyShaderForgeRules.cpp'
)
BASE_PASS = 'TMobileBasePassPSFMobileDirectionalLightAndSHIndirectPolicyLOCAL_LIGHTS_DISABLED'


def shader(after='\tmin16float3 Color = DirectLighting.TotalLight;\n'):
    return (
        'void AccumulateDirectionalLighting(FGBufferData GBuffer, inout FLightAccumulator DirectLighting)\n{\n}\n'
        'void Main(\n\tin float4 SvPosition : SV_Position\n\t)\n{\n'
        '\tmin16float4 DynamicShadowFactors = 1.0f;\n\tfloat DirectionalLightShadow = 1.0f;\n'
        '\tAccumulateDirectionalLighting(GBuffer, MaterialParameters.WorldPosition_CamRelative, CameraVector, '
        'DynamicShadowFactors, DirectionalLightShadow, DirectLighting, EyeIndex);\n'
        '\tmin16float4 LocalLightDynamicShadowFactors = 1.0f;\n' + after + '}\n'
    )


def test_removes_only_the_call_and_keeps_lines():
    source = shader()
    out, reason = unreal_rules.apply('strip-directional-light', source, BASE_PASS)
    assert reason is None
    assert 'AccumulateDirectionalLighting(GBuffer,' not in out
    assert out.count('\n') == source.count('\n')
    assert 'void AccumulateDirectionalLighting(FGBufferData GBuffer' in out
    assert '/* CyShaderForge rule strip-directional-light: removed */' in out


def test_leaves_source_untouched_when_unsafe_or_absent():
    cases = {
        'DirectionalLightShadow is used after the directional light call': shader(
            '\tOut.a = DirectionalLightShadow;\n'
        ),
        'DynamicShadowFactors is used after the directional light call': shader('\tOut = DynamicShadowFactors.x;\n'),
        'several directional light calls in Main': shader('\tAccumulateDirectionalLighting(GBuffer, X);\n'),
        'no directional light call in Main': shader().replace(
            '\tAccumulateDirectionalLighting(GBuffer, Material', '\t//(GBuffer, Material'
        ),
        'no single Main': shader().replace('void Main(', 'void Other('),
    }
    for expected, source in cases.items():
        out, reason = unreal_rules.apply('strip-directional-light', source, BASE_PASS)
        assert (out, reason) == (source, expected)
    assert unreal_rules.apply('strip-directional-light', shader(), 'FPostProcessPS')[1] == 'shader type not covered'
    assert unreal_rules.apply('missing', shader(), BASE_PASS)[1] == 'unknown rule missing'


def test_local_light_names_do_not_block_the_rule():
    out, reason = unreal_rules.apply(
        'strip-directional-light', shader('\tUse(LocalLightDynamicShadowFactors);\n'), BASE_PASS
    )
    assert reason is None
    assert 'Use(LocalLightDynamicShadowFactors);' in out


def test_cpp_twin_uses_the_same_anchors_marker_and_reasons():
    cpp = CPP.read_text(encoding='utf-8')
    python = Path(unreal_rules.__file__).read_text(encoding='utf-8')
    for literal in (
        '\\tAccumulateDirectionalLighting(GBuffer,',
        'TMobileBasePassPS',
        'DirectionalLightShadow',
        'DynamicShadowFactors',
        'strip-directional-light',
        'no single Main',
        'no directional light call in Main',
        'several directional light calls in Main',
        'directional light call is not a single-line statement',
        ' is used after the directional light call',
        'shader type not covered',
        'unknown rule ',
    ):
        assert literal in cpp and literal in python, literal
    assert '/* CyShaderForge rule strip-directional-light: removed */' in cpp
    assert re.search(r"MARKER = '/\* CyShaderForge rule \{rule\}: removed \*/'", python)
