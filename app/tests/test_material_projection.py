import json
from pathlib import Path

import pytest

from cyshaderforge.material_projection import _project_source, prepare_projection


def replay(tmp_path):
    root = tmp_path / 'input'
    root.mkdir()
    fields = [
        'float4(M.BaseColor,M.Opacity)',
        'float4(M.EmissiveColor,M.OpacityMask)',
        'float4(M.Normal,M.Roughness)',
        'float4(M.Tangent,M.Metallic)',
        'M.Subsurface',
        'float4(M.Refraction,M.Specular)',
        'float4(M.AmbientOcclusion,M.Anisotropy,M.PixelDepthOffset,M.SurfaceThickness)',
        'float4(M.Displacement,float(M.ShadingModel),float(M.FrontMaterial.Dummy),0)',
        'float4(P.WorldNormal,0)',
        'float4(P.ReflectionVector,0)',
    ]
    code = '// native generated functions preserved\nfloat native_value() { return 1; }\n'
    code += 'RWStructuredBuffer<float4> CysfOutputs : register(u0,space1);\n'
    code += 'float4 CysfMain(float4 pos:SV_Position):SV_Target0 {\n'
    code += ' float4 view=float4(16,16,1./16,1./16);\n'
    code += ' uint id=(uint(pos.y)*16+uint(pos.x))*10;\n'
    code += ''.join(f' CysfOutputs[id+{i}]={v};\n' for i, v in enumerate(fields))
    code += ' return float4(M.BaseColor,M.Opacity);\n}\n'
    (root / 'original.hlsl').write_text(code)
    (root / 'vertex.hlsl').write_text('float4 MainVS(uint id:SV_VertexID):SV_Position{return 0;}')
    (root / 'params.bin').write_bytes(bytes(16))
    (root / 'unrelated-large-dump.bin').write_bytes(bytes(1000))
    p = {
        'schemaVersion': 2,
        'name': 'unit replay',
        'backend': 'vulkan',
        'source': {
            'file': 'original.hlsl',
            'entry': 'CysfMain',
            'profile': 'ps_6_0',
            'options': ['-O3'],
            'dependencies': [],
        },
        'resources': [
            {
                'name': 'CysfOutputs',
                'space': 1,
                'type': 'structured_buffer',
                'kind': 'uav',
                'register': 0,
                'dtype': 'float32',
                'components': 4,
                'count': 2560,
            },
            {'name': 'Params', 'space': 1, 'type': 'constant_buffer', 'kind': 'cbv', 'register': 0, 'byte_size': 16},
        ],
        'pipeline': {
            'type': 'graphics',
            'stages': {
                'vertex': {
                    'file': 'vertex.hlsl',
                    'entry': 'MainVS',
                    'profile': 'vs_6_0',
                    'options': ['-O3'],
                    'dependencies': [],
                }
            },
            'draw': {'vertex_count': 3, 'instance_count': 1, 'topology': 'triangle_list'},
            'attributes': [],
            'targets': [{'name': 'Frame', 'format': 'rgba32_float', 'extent': [16, 16]}],
        },
        'tests': [
            {
                'id': 'a',
                'count': 256,
                'constants': [],
                'buffers': {'CysfOutputs': {'generator': 'fill', 'value': 0}, 'Params': {'file': 'params.bin'}},
            }
        ],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {
            'allow_precision_change': False,
            'allow_approximation': False,
            'allow_thread_group_change': False,
        },
        'benchmark': {'cases': ['a'], 'warmup': 8, 'repetitions': 11, 'rounds': 2, 'max_cv': 0.1, 'min_gain': 0.03},
    }
    (root / 'project.cysf.json').write_text(json.dumps(p))
    return root / 'project.cysf.json', code


def test_projection_preserves_native_code_and_inputs_without_copying_unrelated_files(tmp_path):
    source, code = replay(tmp_path)
    candidate = tmp_path / 'candidate.hlsl'
    candidate.write_text(code.replace('return 1;', 'return 2;'))
    dest = tmp_path / 'projection'
    plan = prepare_projection(source, dest, cases=['a'], candidate=candidate, width=64, height=32)
    project = json.loads((dest / 'project.cysf.json').read_text())
    projected = (dest / 'original.hlsl').read_text()
    assert projected.startswith('// native generated functions preserved\nfloat native_value() { return 1; }')
    assert 'return float4(M.EmissiveColor,M.Opacity);' in projected
    assert 'float4(64,32,1./64,1./32)' in projected
    assert 'CysfOutputs' not in projected
    assert 'return 2;' in (dest / 'candidate.hlsl').read_text()
    assert (source.parent / 'original.hlsl').read_text() == code
    assert (dest / 'params.bin').read_bytes() == (source.parent / 'params.bin').read_bytes()
    assert not (dest / 'unrelated-large-dump.bin').exists()
    assert project['tests'][0]['count'] == 64 * 32
    assert project['comparison'] == {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'}
    assert plan['game_gain_claim'] is None and not plan['validated']


def test_budget_and_plan_only_do_not_write_files(tmp_path):
    source, _ = replay(tmp_path)
    dest = tmp_path / 'projection'
    with pytest.raises(ValueError, match='exceeds budget'):
        prepare_projection(source, dest, cases=['a'], budget_bytes=1024)
    assert not dest.exists()
    plan = prepare_projection(source, dest, cases=['a'], plan_only=True)
    assert plan['estimated_two_variant_trial_bytes'] > 128 * 128 * 16
    assert not dest.exists()


def test_unknown_shader_side_effects_are_never_silently_discarded(tmp_path):
    _, code = replay(tmp_path)
    code = code.replace(' CysfOutputs[id+5]=', ' side_effect();\n CysfOutputs[id+5]=')
    with pytest.raises(ValueError, match='Unrecognized attribute writeback'):
        _project_source(code, 128, 128)


def test_modified_candidate_wrapper_is_rejected_before_writes(tmp_path):
    source, code = replay(tmp_path)
    candidate = tmp_path / 'candidate.hlsl'
    candidate.write_text(code.replace('M.BaseColor,M.Opacity', 'M.BaseColor+1,M.Opacity'))
    with pytest.raises(ValueError, match='Candidate changed the replay wrapper'):
        prepare_projection(source, tmp_path / 'projection', cases=['a'], candidate=candidate)
    assert not (tmp_path / 'projection').exists()


@pytest.mark.parametrize('cases', [[], ['unknown'], ['a', 'a']])
def test_unknown_or_duplicate_cases_are_rejected(tmp_path, cases):
    source, _ = replay(tmp_path)
    with pytest.raises(ValueError, match='case IDs'):
        prepare_projection(source, tmp_path / 'projection', cases=cases)


def test_explicit_reference_output_requires_new_oracle(tmp_path):
    source, _ = replay(tmp_path)
    p = json.loads(source.read_text())
    (source.parent / 'expected.bin').write_bytes(bytes(40960))
    (source.parent / 'frame.bin').write_bytes(bytes(4096))
    p['tests'][0]['expected'] = {'CysfOutputs': 'expected.bin', 'Frame': 'frame.bin'}
    source.write_text(json.dumps(p))
    with pytest.raises(ValueError, match='oracles'):
        prepare_projection(source, tmp_path / 'projection', cases=['a'])


def test_surface_projection_keeps_base_color_and_normal_live():
    from cyshaderforge.material_projection import PROJECTIONS, _project_source
    import pytest

    assert 'M.Normal' in PROJECTIONS['surface'] and 'M.BaseColor' in PROJECTIONS['surface']
    with pytest.raises(ValueError, match='Projection attributes'):
        _project_source('', 16, 16, 'unknown')
