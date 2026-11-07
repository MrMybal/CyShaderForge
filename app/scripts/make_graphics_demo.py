"""Controlled raster scenes and CPU image oracles, including every classic stage."""

import copy
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values

COMMON = '''struct VOut { float4 position:SV_Position; float2 uv:TEXCOORD0; };
struct Factors { float edges[3]:SV_TessFactor; float inside:SV_InsideTessFactor; };'''
VERTEX = '''#include "common.hlsli"
VOut main(uint id:SV_VertexID) { float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
VOut o; o.position=float4(positions[id],0,1); o.uv=positions[id]*float2(.5,-.5)+.5; return o; }'''
PIXEL = '''#include "common.hlsli"
float4 main(VOut input):SV_Target0 { return float4(.25,.5,.75,1); }'''
GEOMETRY = '''#include "common.hlsli"
[maxvertexcount(3)] void main(triangle VOut input[3],inout TriangleStream<VOut> stream) {
 for(uint i=0;i<3;i++) { stream.Append(input[i]); } }'''
HULL = '''#include "common.hlsli"
Factors patch(InputPatch<VOut,3> points) { Factors f; f.edges[0]=1; f.edges[1]=1; f.edges[2]=1; f.inside=1; return f; }
[domain("tri")][partitioning("integer")][outputtopology("triangle_cw")][outputcontrolpoints(3)][patchconstantfunc("patch")]
VOut main(InputPatch<VOut,3> points,uint id:SV_OutputControlPointID) { return points[id]; }'''
DOMAIN = '''#include "common.hlsli"
[domain("tri")] VOut main(Factors f,float3 bary:SV_DomainLocation,const OutputPatch<VOut,3> points) {
 VOut o; o.position=points[0].position*bary.x+points[1].position*bary.y+points[2].position*bary.z;
 o.uv=points[0].uv*bary.x+points[1].uv*bary.y+points[2].uv*bary.z; return o; }'''


def write_demo(root=None):
    root = root or ROOT / 'app/demo/graphics'
    prefix = {'vertex': 'vs', 'pixel': 'ps', 'geometry': 'gs', 'hull': 'hs', 'domain': 'ds'}
    cases = [
        ('pixel', 'pixel', ['vertex', 'pixel']),
        ('vertex', 'vertex', ['vertex', 'pixel']),
        ('geometry', 'geometry', ['vertex', 'pixel', 'geometry']),
        ('hull', 'hull', ['vertex', 'pixel', 'hull', 'domain']),
        ('domain', 'domain', ['vertex', 'pixel', 'hull', 'domain']),
        ('textured', 'pixel', ['vertex', 'pixel']),
        ('indexed', 'vertex', ['vertex', 'pixel']),
    ]
    shaders = {'vertex': VERTEX, 'pixel': PIXEL, 'geometry': GEOMETRY, 'hull': HULL, 'domain': DOMAIN}
    for name, selected, names in cases:
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        files = shaders.copy()
        resources = []
        buffers = {}
        width, height = 16, 8
        expected = [[0.25, 0.5, 0.75, 1.0]] * (width * height)
        if name == 'textured':
            files['pixel'] = '''#include "common.hlsli"
Texture2D<float4> Image:register(t1,space1); SamplerState Point:register(s2,space1);
float4 main(VOut input):SV_Target0 { return Image.SampleLevel(Point,input.uv,0); }'''
            resources = [
                {
                    'name': 'Image',
                    'type': 'texture',
                    'kind': 'srv',
                    'register': 1,
                    'space': 1,
                    'dimension': '2d',
                    'extent': [width, height, 1],
                    'format': 'rgba32_float',
                },
                {
                    'name': 'Point',
                    'type': 'sampler',
                    'kind': 'sampler',
                    'register': 2,
                    'space': 1,
                    'filter': 'point',
                    'address': 'clamp',
                },
            ]
            expected = [[x * 0.25, y * 0.25, 0.5, 1.0] for y in range(height) for x in range(width)]
            buffers = {'Image': {'values': expected}}
        draw = {'vertex_count': 3, 'instance_count': 1, 'topology': 'triangle_list'}
        if 'hull' in names:
            draw.update(topology='patch_list', patch_control_points=3)
        attributes = []
        if name == 'indexed':
            files['vertex'] = '''#include "common.hlsli"
VOut main(float2 position:POSITION) { VOut o; o.position=float4(position,0,1); o.uv=0; return o; }'''
            resources = [
                {
                    'name': 'Vertices',
                    'type': 'vertex_buffer',
                    'kind': 'vertex',
                    'register': 0,
                    'dtype': 'struct',
                    'stride': 8,
                    'count': 3,
                    'fields': [{'name': 'position', 'dtype': 'float32', 'components': 2, 'offset': 0}],
                },
                {
                    'name': 'Indices',
                    'type': 'index_buffer',
                    'kind': 'index',
                    'register': 0,
                    'dtype': 'uint16',
                    'count': 3,
                },
            ]
            buffers = {
                'Vertices': {'values': [{'position': [-1, -1]}, {'position': [-1, 3]}, {'position': [3, -1]}]},
                'Indices': {'values': [0, 1, 2]},
            }
            draw.pop('vertex_count')
            draw['index_count'] = 3
            attributes = [{'semantic': 'POSITION', 'location': 0, 'slot': 0, 'format': 'rg32_float', 'offset': 0}]

        def source(stage):
            return {
                'file': stage + '.hlsl',
                'entry': 'main',
                'profile': prefix[stage] + '_6_0',
                'options': ['-O3'],
                'dependencies': ['common.hlsli'],
            }

        project = {
            'schemaVersion': 2,
            'name': 'Offscreen ' + name,
            'backend': 'd3d12',
            'source': source(selected),
            'resources': resources,
            'pipeline': {
                'type': 'graphics',
                'stages': {s: source(s) for s in names if s != selected},
                'target': {'name': 'Frame', 'format': 'rgba32_float', 'extent': [width, height]},
                'draw': draw,
                'attributes': attributes,
            },
            'tests': [
                {
                    'id': 'frame',
                    'count': width * height,
                    'constants': [],
                    'buffers': buffers,
                    'expected': {'Frame': 'Frame.expected.bin'},
                }
            ],
            'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
            'constraints': {
                'allow_precision_change': False,
                'allow_approximation': False,
                'allow_thread_group_change': True,
            },
            'benchmark': {
                'cases': ['frame'],
                'warmup': 2,
                'repetitions': 7,
                'rounds': 2,
                'max_cv': 0.2,
                'min_gain': 0.03,
            },
        }
        (directory / 'common.hlsli').write_text(COMMON + '\n', encoding='utf8')
        for stage in names:
            (directory / (stage + '.hlsl')).write_text(files[stage] + '\n', encoding='utf8')
        (directory / 'correct.hlsl').write_text(
            files[selected] + '\n// Identity candidate: exercise the complete raster validation cycle.\n',
            encoding='utf8',
        )
        (directory / 'Frame.expected.bin').write_bytes(
            pack_values(
                {'type': 'texture', 'format': 'rgba32_float', 'extent': [width, height, 1]}, width * height, expected
            )
        )
        for backend in ('d3d12', 'vulkan'):
            write_json(directory / f'project.{backend}.cysf.json', {**project, 'backend': backend})
    print(root)


if __name__ == '__main__':
    write_demo()
