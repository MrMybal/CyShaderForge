"""Mesh/task replay fixtures with CPU image and UAV oracles, including culling."""

import copy
import struct
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values

SCENES = [
    'mesh',
    'amplification',
    'mesh-grid',
    'amplification-grid',
    'mesh-resources',
    'amplification-resources',
    'mesh-primitive',
    'mesh-msaa-depth',
    'mesh-empty',
]
COMMON = '''struct VOut { float4 position:SV_Position; float4 color:COLOR0; };
struct Payload { uint4 rgba; uint base; };
cbuffer Constants:register(b0) { uint4 Rgba; uint Cull; uint3 Padding; };
#ifdef __spirv__
#define PER_PRIMITIVE [[vk::ext_decorate(5271)]]
#define MESH_FRAGMENT [[vk::ext_extension("SPV_EXT_mesh_shader")]] [[vk::ext_capability(5283)]]
#else
#define PER_PRIMITIVE
#define MESH_FRAGMENT
#endif
'''
MESH = '''#include "common.hlsli"
[outputtopology("triangle")][numthreads(32,1,1)]
void main(uint t:SV_GroupIndex, out vertices VOut vertices[3],out indices uint3 triangles[1]) {
    SetMeshOutputCounts(3,1);
    float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
    if(t<3) { vertices[t].position=float4(positions[t],0,1); vertices[t].color=asfloat(Rgba); }
    if(t==0) triangles[0]=uint3(0,1,2);
}'''
TASK = '''#include "common.hlsli"
groupshared Payload payload;
[numthreads(32,1,1)] void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID) {
    if(t==0) { payload.rgba=Rgba; payload.base=group.x*4; }
    GroupMemoryBarrierWithGroupSync();
    DispatchMesh(Cull==0?1:0,1,1,payload);
}'''
PIXEL = '''#include "common.hlsli"
float4 main(VOut input):SV_Target0 { return input.color; }'''


def write_demo():
    root = ROOT / 'app/demo/mesh'
    for scene in SCENES:
        folder = root / scene
        folder.mkdir(parents=True, exist_ok=True)
        mesh = MESH
        task = TASK
        pixel = PIXEL
        amplification = scene.startswith('amplification')
        grid = scene.endswith('grid')
        selected = 'amplification' if amplification else 'mesh'
        resources = []
        base_buffers = {}
        outputs = {'Frame': 'rgba32_float'}
        groups = [1, 1, 1]
        if amplification:
            mesh = mesh.replace('uint t:SV_GroupIndex,', 'uint t:SV_GroupIndex,in payload Payload payload,').replace(
                'asfloat(Rgba)', 'asfloat(payload.rgba)'
            )
        if grid:
            groups = [2, 1, 1] if amplification else [2, 2, 2]
            if amplification:
                task = task.replace('Cull==0?1:0,1,1', 'Cull==0?2:0,2,1')
            mesh = (
                '''#include "common.hlsli"
[outputtopology("triangle")][numthreads(32,1,1)]
void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID,PAYLOAD out vertices VOut vertices[4],out indices uint3 triangles[2]) {
    uint tile=TILE;
    float2 start=float2(-1.0+float(tile%4)*.5,-1.0+float(tile/4));
    float2 corners[4]={float2(0,0),float2(0,1),float2(.5,0),float2(.5,1)};
    SetMeshOutputCounts(4,2);
    if(t<4) { vertices[t].position=float4(start+corners[t],0,1); vertices[t].color=asfloat(COLOR)+float4(tile*.125,0,0,0); }
    if(t==0) { triangles[0]=uint3(0,1,2); triangles[1]=uint3(2,1,3); }
}'''.replace('PAYLOAD', 'in payload Payload payload,' if amplification else '')
                .replace('TILE', 'payload.base+group.x+2*group.y' if amplification else 'group.x+2*group.y+4*group.z')
                .replace('COLOR', 'payload.rgba' if amplification else 'Rgba')
            )
        if scene == 'mesh-resources':
            resources = [
                {
                    'name': 'Positions',
                    'type': 'structured_buffer',
                    'kind': 'srv',
                    'register': 1,
                    'space': 1,
                    'dtype': 'float32',
                    'components': 2,
                    'count': 3,
                },
                {
                    'name': 'Counter',
                    'type': 'structured_buffer',
                    'kind': 'uav',
                    'register': 2,
                    'space': 1,
                    'dtype': 'uint32',
                    'count': 1,
                },
            ]
            base_buffers = {
                'Positions': {'values': [[-1, -1], [-1, 3], [3, -1]]},
                'Counter': {'generator': 'fill', 'value': 0},
            }
            mesh = (
                mesh.replace(
                    '[outputtopology',
                    'StructuredBuffer<float2> Positions:register(t1,space1);\nRWStructuredBuffer<uint> Counter:register(u2,space1);\n[outputtopology',
                )
                .replace('positions[t]', 'Positions[t]')
                .replace(
                    'if(t==0) triangles[0]=uint3(0,1,2);', 'if(t==0) { triangles[0]=uint3(0,1,2); Counter[0]+=17; }'
                )
            )
            outputs['Counter'] = 'r32_uint'
        if scene == 'amplification-resources':
            resources = [
                {
                    'name': 'Control',
                    'type': 'structured_buffer',
                    'kind': 'srv',
                    'register': 1,
                    'space': 1,
                    'dtype': 'uint32',
                    'count': 1,
                },
                {
                    'name': 'Counter',
                    'type': 'structured_buffer',
                    'kind': 'uav',
                    'register': 2,
                    'space': 1,
                    'dtype': 'uint32',
                    'count': 1,
                },
            ]
            base_buffers = {'Control': {'generator': 'fill', 'value': 1}, 'Counter': {'generator': 'fill', 'value': 0}}
            task = (
                task.replace(
                    'groupshared Payload',
                    'StructuredBuffer<uint> Control:register(t1,space1);\nRWStructuredBuffer<uint> Counter:register(u2,space1);\ngroupshared Payload',
                )
                .replace('payload.base=group.x*4;', 'payload.base=group.x*4; Counter[0]+=7;')
                .replace('Cull==0?1:0', 'Control[0]')
            )
            outputs['Counter'] = 'r32_uint'
        if scene == 'mesh-primitive':
            mesh = (
                mesh.replace(
                    '[outputtopology',
                    'struct Primitive { uint id:TEXCOORD1; bool culled:SV_CullPrimitive; };\n[outputtopology',
                )
                .replace(
                    'out indices uint3 triangles[1]', 'out indices uint3 triangles[1],out primitives Primitive prim[1]'
                )
                .replace(
                    'if(t==0) triangles[0]=uint3(0,1,2);',
                    'if(t==0) { triangles[0]=uint3(0,1,2); prim[0].id=7; prim[0].culled=Cull!=0; }',
                )
            )
            pixel = (
                pixel.replace('VOut input)', 'VOut input, PER_PRIMITIVE nointerpolation uint primitive:TEXCOORD1)')
                .replace('return input.color;', 'return input.color+float4(primitive*.125,0,0,0);')
                .replace('float4 main', 'MESH_FRAGMENT float4 main')
            )
        if scene == 'mesh-empty':
            groups = [0, 1, 1]

        def source(stage):
            return {
                'file': stage + '.hlsl',
                'entry': 'main',
                'profile': {'mesh': 'ms_6_5', 'amplification': 'as_6_5', 'pixel': 'ps_6_5'}[stage],
                'options': ['-O3'],
                'dependencies': ['common.hlsli'],
            }

        stages = ['mesh', 'pixel'] + (['amplification'] if amplification else [])
        p = {
            'schemaVersion': 2,
            'name': 'Mesh replay ' + scene,
            'backend': 'd3d12',
            'source': source(selected),
            'resources': resources,
            'pipeline': {
                'type': 'graphics',
                'stages': {s: source(s) for s in stages if s != selected},
                'target': {'name': 'Frame', 'format': 'rgba32_float', 'extent': [16, 8]},
                'draw': {'mesh_groups': groups},
            },
            'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
            'constraints': {
                'allow_precision_change': False,
                'allow_approximation': False,
                'allow_thread_group_change': True,
            },
            'tests': [],
            'benchmark': {
                'cases': ['normal'],
                'warmup': 2,
                'repetitions': 7,
                'rounds': 2,
                'max_cv': 0.2,
                'min_gain': 0.03,
            },
        }
        if scene == 'mesh-msaa-depth':
            p['pipeline'].update(samples=4, depth_stencil={'format': 'd32_float_s8_uint', 'stencil_test': True})
        test_cases = [('normal', [0.25, 0.5, 0.75, 1.0], 0), ('other-color', [0.5, 0.25, 0.125, 0.5], 0)]
        if amplification or scene == 'mesh-primitive':
            test_cases.append(('culled', [1.0, 0.5, 0.25, 1.0], 1))
        for id, color, cull in test_cases:
            buffers = copy.deepcopy(base_buffers)
            if scene == 'amplification-resources':
                buffers['Control']['value'] = 1 - cull
            constants = list(struct.unpack('<4I', struct.pack('<4f', *color))) + [cull, 0, 0, 0]
            visible = scene != 'mesh-empty' and not cull
            values = []
            for y in range(8):
                for x in range(16):
                    c = color.copy() if visible else [0.0, 0, 0, 0]
                    if visible and grid:
                        c[0] += (x // 4 + (1 - y // 4) * 4) * 0.125
                    if visible and scene == 'mesh-primitive':
                        c[0] += 0.875
                    values.append(c)
            expected = {}
            for name, fmt in outputs.items():
                vals = values if name == 'Frame' else [17 if scene == 'mesh-resources' else 7]
                r = {'type': 'texture', 'format': fmt, 'extent': [16, 8, 1] if name == 'Frame' else [1, 1, 1]}
                file = id + '.' + name + '.expected.bin'
                (folder / file).write_bytes(pack_values(r, 128 if name == 'Frame' else 1, vals))
                expected[name] = file
            p['tests'].append(
                {'id': id, 'count': 128, 'constants': constants, 'buffers': buffers, 'expected': expected}
            )
        shaders = {'mesh': mesh, 'amplification': task, 'pixel': pixel}
        (folder / 'common.hlsli').write_text(COMMON, encoding='utf8')
        for stage in stages:
            (folder / (stage + '.hlsl')).write_text(shaders[stage] + '\n', encoding='utf8')
        correct = shaders[selected].replace('numthreads(32,1,1)', 'numthreads(16,1,1)')
        (folder / 'correct.hlsl').write_text(correct + '\n', encoding='utf8')
        wrong = (
            shaders[selected].replace('payload.rgba=Rgba', 'payload.rgba=uint4(0,0,0,0)')
            if amplification
            else shaders[selected].replace('vertices[t].color=asfloat(Rgba)', 'vertices[t].color=float4(0,0,0,0)')
        )
        (folder / 'incorrect.hlsl').write_text(wrong + '\n', encoding='utf8')
        for backend in ('d3d12', 'vulkan'):
            write_json(folder / f'project.{backend}.cysf.json', {**p, 'backend': backend})
    print(root)


if __name__ == '__main__':
    write_demo()
