"""Deterministic attachment/state fixtures; CPU oracles use exact binary fractions."""

import copy
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values

SCENES = [
    'mrt',
    'mrt-blend',
    'blend',
    'write-mask',
    'depth',
    'depth-no-write',
    'depth-greater',
    'depth-export',
    'stencil',
    'stencil-fail',
    'stencil-depth-fail',
    'msaa',
    'msaa-depth',
    'alpha-coverage',
]


def write_demo():
    root = ROOT / 'app/demo/graphics'
    base = root / 'pixel/project.d3d12.cysf.json'
    import json

    template = json.loads(base.read_text(encoding='utf8'))
    common = (root / 'pixel/common.hlsli').read_text(encoding='utf8')
    vertex = (root / 'pixel/vertex.hlsl').read_text(encoding='utf8')
    for scene in SCENES:
        folder = root / scene
        folder.mkdir(parents=True, exist_ok=True)
        p = copy.deepcopy(template)
        p['name'] = 'Raster state ' + scene
        pipeline = p['pipeline']
        target = pipeline['target']
        expected = {'Frame': ([0.25, 0.5, 0.75, 1.0], 'rgba32_float')}
        vs = vertex
        ps = '#include "common.hlsli"\nfloat4 main(VOut input):SV_Target0 { return float4(.25,.5,.75,1); }'
        if scene in ('mrt', 'mrt-blend'):
            n = 8 if scene == 'mrt' else 2
            pipeline['targets'] = [{**target, 'name': 'Frame' if i == 0 else 'Aux' + str(i)} for i in range(n)]
            pipeline.pop('target')
            if scene == 'mrt':
                pipeline['targets'][-1]['format'] = 'rgba32_uint'
                ps = (
                    'struct O {'
                    + ''.join(('uint4' if i == n - 1 else 'float4') + f' c{i}:SV_Target{i};' for i in range(n))
                    + '}; O main() { O o;'
                    + ''.join(
                        f'o.c{i}=' + ('uint4(3,7,11,19)' if i == n - 1 else f'float4({i + 1},.25,.5,1)') + ';'
                        for i in range(n)
                    )
                    + 'return o; }'
                )
                expected = {
                    t['name']: ([3, 7, 11, 19] if i == n - 1 else [i + 1, 0.25, 0.5, 1.0], t['format'])
                    for i, t in enumerate(pipeline['targets'])
                }
            else:
                ps = 'struct O { float4 c0:SV_Target0; float4 c1:SV_Target1; }; O main() { O o; o.c0=float4(.25,.5,.75,1); o.c1=float4(.5,.25,.125,.5); return o; }'
                pipeline['targets'][1].update(
                    clear=[0.25, 0.5, 0.75, 1],
                    blend={'enable': True, 'src_color': 'constant', 'dst_color': 'one_minus_constant'},
                )
                pipeline['blend_constants'] = [0.25, 0.5, 0.75, 1]
                expected['Aux1'] = ([0.3125, 0.375, 0.28125, 0.5], 'rgba32_float')
        if scene in ('blend', 'write-mask'):
            ps = 'float4 main():SV_Target0 { return float4(.5,.25,.125,.5); }'
            target.update(
                clear=[0.25, 0.5, 0.75, 1],
                blend={'enable': True, 'src_color': 'src_alpha', 'dst_color': 'one_minus_src_alpha'},
            )
            expected['Frame'] = ([0.375, 0.375, 0.4375, 0.5], 'rgba32_float')
            if scene == 'write-mask':
                target['blend']['write_mask'] = 'rb'
                expected['Frame'] = ([0.375, 0.5, 0.4375, 1.0], 'rgba32_float')
        if scene.startswith('depth') and scene != 'depth-export':
            vs = (
                vertex.replace('positions[id]', 'positions[id%3]')
                .replace('float4(positions[id%3],0,1)', 'float4(positions[id%3],id<3?.25:.75,1)')
                .replace('o.uv=positions[id%3]*float2(.5,-.5)+.5', 'o.uv=float2(id<3?0:1,0)')
            )
            ps = '#include "common.hlsli"\nfloat4 main(VOut input):SV_Target0 { return input.uv.x<.5?float4(1,0,0,1):float4(0,1,0,1); }'
            pipeline['draw']['vertex_count'] = 6
            pipeline['depth_stencil'] = {'format': 'd32_float', 'depth_output': 'Depth'}
            expected = {'Frame': ([1.0, 0, 0, 1], 'rgba32_float'), 'Depth': (0.25, 'r32_float')}
            if scene == 'depth-no-write':
                pipeline['depth_stencil']['depth_write'] = False
                expected = {'Frame': ([0.0, 1, 0, 1], 'rgba32_float'), 'Depth': (1.0, 'r32_float')}
            if scene == 'depth-greater':
                pipeline['depth_stencil'].update(clear_depth=0, depth_compare='greater')
                expected = {'Frame': ([0.0, 1, 0, 1], 'rgba32_float'), 'Depth': (0.75, 'r32_float')}
        if scene == 'depth-export':
            ps = 'struct O { float4 c:SV_Target0; float d:SV_Depth; }; O main() { O o; o.c=float4(.25,.5,.75,1); o.d=.375; return o; }'
            pipeline['depth_stencil'] = {'format': 'd32_float', 'depth_output': 'Depth'}
            expected['Depth'] = (0.375, 'r32_float')
        if scene.startswith('stencil'):
            d = {
                'format': 'd32_float_s8_uint',
                'depth_test': False,
                'stencil_test': True,
                'clear_stencil': 7,
                'stencil_reference': 7,
                'depth_output': 'Depth',
                'stencil_output': 'Stencil',
                'front': {'compare': 'equal', 'pass': 'increment_wrap'},
                'back': {'compare': 'equal', 'pass': 'increment_wrap'},
            }
            pipeline['depth_stencil'] = d
            expected.update(Depth=(1.0, 'r32_float'), Stencil=(8, 'r8_uint'))
            if scene == 'stencil-fail':
                d['stencil_reference'] = 3
                for f in ('front', 'back'):
                    d[f] = {'compare': 'equal', 'fail': 'invert'}
                expected.update(Frame=([0.0, 0, 0, 0], 'rgba32_float'), Stencil=(248, 'r8_uint'))
            if scene == 'stencil-depth-fail':
                d.update(depth_test=True, clear_depth=0, stencil_reference=13)
                for f in ('front', 'back'):
                    d[f] = {'compare': 'always', 'depth_fail': 'replace'}
                expected.update(
                    Frame=([0.0, 0, 0, 0], 'rgba32_float'), Depth=(0.0, 'r32_float'), Stencil=(13, 'r8_uint')
                )
        if scene in ('msaa', 'msaa-depth', 'alpha-coverage'):
            pipeline['samples'] = 4
            if scene == 'msaa-depth':
                pipeline['depth_stencil'] = {'format': 'd32_float_s8_uint', 'stencil_test': True}
            if scene == 'alpha-coverage':
                pipeline['alpha_to_coverage'] = True
                ps = 'float4 main():SV_Target0 { return float4(1,1,1,0); }'
                expected['Frame'] = ([0.0, 0, 0, 0], 'rgba32_float')
        for name, text in [
            ('common.hlsli', common),
            ('vertex.hlsl', vs),
            ('pixel.hlsl', ps),
            ('correct.hlsl', ps + '\n// Identity candidate; no speedup claim.\n'),
        ]:
            (folder / name).write_text(text, encoding='utf8')
        p['tests'][0]['expected'] = {}
        for name, (value, fmt) in expected.items():
            r = {'type': 'texture', 'format': fmt, 'extent': [16, 8, 1]}
            (folder / (name + '.expected.bin')).write_bytes(pack_values(r, 128, [value] * 128))
            p['tests'][0]['expected'][name] = name + '.expected.bin'
        wrong = (
            ps.replace('uint4(3,7,11,19)', 'uint4(3,7,11,23)')
            if scene == 'mrt'
            else ps.replace('o.d=.375', 'o.d=.5')
            if scene == 'depth-export'
            else None
        )
        if wrong:
            (folder / 'incorrect.hlsl').write_text(wrong, encoding='utf8')
        for backend in ('d3d12', 'vulkan'):
            write_json(folder / f'project.{backend}.cysf.json', {**p, 'backend': backend})
    print(root)


if __name__ == '__main__':
    write_demo()
