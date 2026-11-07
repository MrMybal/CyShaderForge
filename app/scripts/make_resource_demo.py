"""Real fixtures and independent CPU oracles for the extended resource contract."""

import copy
from pathlib import Path
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values


def scenarios():
    result = []
    base = {
        'schemaVersion': 2,
        'name': '',
        'backend': 'd3d12',
        'source': {'file': 'shader.hlsl', 'entry': 'main', 'profile': 'cs_6_0', 'options': ['-O3']},
        'resources': [],
        'tests': [],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {
            'allow_precision_change': False,
            'allow_approximation': False,
            'allow_thread_group_change': True,
        },
        'benchmark': {
            'cases': ['fixture'],
            'warmup': 2,
            'repetitions': 7,
            'rounds': 2,
            'max_cv': 0.2,
            'min_gain': 0.03,
        },
    }

    def make(name, resources, shader, fixtures, expected, *, count=65, constants=None, elements=None):
        p = copy.deepcopy(base)
        p['name'] = name
        p['resources'] = resources
        case = {
            'id': 'fixture',
            'count': count,
            'constants': constants or [],
            'buffers': fixtures,
            'expected': {k: k + '.expected.bin' for k in expected},
        }
        if elements:
            case['elements'] = elements
        p['tests'] = [case]
        result.append((name, p, shader, expected))

    def buffer(name, kind, **kw):
        return {'name': name, 'type': 'structured_buffer', 'kind': kind, 'register': 0, 'dtype': 'uint32', **kw}

    layout = [
        {'name': 'position', 'dtype': 'float32', 'components': 2, 'offset': 0},
        {'name': 'id', 'dtype': 'uint32', 'offset': 8},
        {'name': 'weight', 'dtype': 'float32', 'offset': 12},
    ]
    records = [{'position': [n * 0.25, n * -0.5], 'id': n, 'weight': n * 0.125} for n in range(65)]
    expected = [
        {
            'position': [r['position'][0] * 2 + 1, r['position'][1] * 2 - 1],
            'id': r['id'] ^ 123,
            'weight': r['weight'] + 1,
        }
        for r in records
    ]
    r = [
        buffer('Input', 'srv', dtype='struct', stride=16, fields=layout),
        buffer('Output', 'uav', dtype='struct', stride=16, fields=layout),
    ]
    make(
        'structured',
        r,
        '''struct Record { float2 position; uint id; float weight; };
StructuredBuffer<Record> Input:register(t0); RWStructuredBuffer<Record> Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=65) return; Record r=Input[id.x]; r.position=r.position*2+float2(1,-1); r.id^=123; r.weight+=1; Output[id.x]=r; }''',
        {
            'Input': {'values': records},
            'Output': {'generator': 'fill', 'value': {'position': [0, 0], 'id': 0, 'weight': 0}},
        },
        {'Output': pack_values(r[1], 65, expected)},
    )
    r = [buffer('Input', 'srv', components=4, dtype='float32'), buffer('Output', 'uav', components=4, dtype='float32')]
    values = [[i * 0.25, -i * 0.25, 1.0, 2.0] for i in range(65)]
    make(
        'vectors',
        r,
        '''StructuredBuffer<float4> Input:register(t0); RWStructuredBuffer<float4> Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<65) Output[id.x]=Input[id.x]*2+1; }''',
        {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': 0}},
        {'Output': pack_values(r[1], 65, [[v * 2 + 1 for v in a] for a in values])},
    )
    for type, name, hlsl in [
        ('byte_address_buffer', 'raw', 'ByteAddressBuffer'),
        ('typed_buffer', 'typed', 'Buffer<uint>'),
    ]:
        r = [buffer('Input', 'srv', type=type, space=1), buffer('Output', 'uav', type=type, space=1)]
        expression = 'Input.Load(id.x*4)' if type == 'byte_address_buffer' else 'Input[id.x]'
        store = 'Output.Store(id.x*4,value)' if type == 'byte_address_buffer' else 'Output[id.x]=value'
        output = 'RWByteAddressBuffer' if type == 'byte_address_buffer' else 'RWBuffer<uint>'
        shader = f'''{hlsl} Input:register(t0,space1); {output} Output:register(u0,space1);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {{ if(id.x>=65) return; uint value={expression}*3+7; {store}; }}'''
        make(
            name,
            r,
            shader,
            {'Input': {'values': list(range(65))}, 'Output': {'generator': 'fill', 'value': 0}},
            {'Output': pack_values(r[1], 65, [i * 3 + 7 for i in range(65)])},
        )
    r = [
        buffer('Output', 'uav'),
        {'name': 'Parameters', 'kind': 'cbv', 'register': 2, 'space': 1, 'type': 'constant_buffer', 'byte_size': 16},
    ]
    make(
        'cbuffer',
        r,
        '''RWStructuredBuffer<uint> Output:register(u0);
cbuffer Params:register(b2,space1) { uint Count; uint Factor; uint Bias; uint Reserved; }
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<Count) Output[id.x]=id.x*Factor+Bias; }''',
        {'Output': {'generator': 'fill', 'value': 0}, 'Parameters': {'values': [65, 3, 7, 0]}},
        {'Output': pack_values(r[0], 65, [i * 3 + 7 for i in range(65)])},
    )
    for dim, extent, layers in [
        ('1d', [9, 1, 1], 1),
        ('2d', [15, 7, 1], 1),
        ('3d', [5, 3, 2], 1),
        ('2d', [5, 3, 1], 2),
    ]:
        name = 'texture-' + dim + ('-array' if layers > 1 else '')
        r = [
            {
                'name': 'Input',
                'kind': 'srv',
                'register': 0,
                'type': 'texture',
                'format': 'rgba32_float',
                'dimension': dim,
                'extent': extent,
                'layers': layers,
            },
            {
                'name': 'Output',
                'kind': 'uav',
                'register': 0,
                'type': 'texture',
                'format': 'rgba32_float',
                'dimension': dim,
                'extent': extent,
                'layers': layers,
            },
        ]
        count = extent[0] * extent[1] * extent[2] * layers
        values = [[i * 0.25, 1.0, 2.0, 3.0] for i in range(count)]
        hd = '1D' if dim == '1d' else '3D' if dim == '3d' else '2DArray' if layers > 1 else '2D'
        index = 'id.x' if dim == '1d' else 'id' if dim == '3d' or layers > 1 else 'id.xy'
        limit = [*extent]
        limit[2] = layers if layers > 1 else extent[2]
        load = f'int{len(limit) if hd in ("1D", "2D") else 4}'
        coord = 'int2(id.x,0)' if dim == '1d' else 'int4(id,0)' if dim == '3d' or layers > 1 else 'int3(id.xy,0)'
        shader = f'''Texture{hd}<float4> Input:register(t0); RWTexture{hd}<float4> Output:register(u0);
[numthreads(4,4,1)] void main(uint3 id:SV_DispatchThreadID) {{ if(any(id>=uint3({limit[0]},{limit[1]},{limit[2]}))) return; Output[{index}]=Input.Load({coord})*2+1; }}'''
        make(
            name,
            r,
            shader,
            {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': 0}},
            {'Output': pack_values(r[1], count, [[v * 2 + 1 for v in a] for a in values])},
            count=count,
            elements=limit,
        )
    r = [
        {
            'name': 'Input',
            'kind': 'srv',
            'register': 0,
            'type': 'texture',
            'format': 'rgba32_float',
            'dimension': '2d',
            'extent': [16, 8, 1],
        },
        buffer('Output', 'uav', dtype='float32', components=4),
        {'name': 'Linear', 'kind': 'sampler', 'register': 0, 'type': 'sampler', 'filter': 'linear', 'address': 'clamp'},
    ]
    values = [[i % 16 * 0.25, i // 16 * 0.25, 1.0, 2.0] for i in range(128)]
    make(
        'sampler',
        r,
        '''Texture2D<float4> Input:register(t0); SamplerState Linear:register(s0); RWStructuredBuffer<float4> Output:register(u0);
[numthreads(8,8,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=16||id.y>=8) return; Output[id.y*16+id.x]=Input.SampleLevel(Linear,(float2(id.xy)+.5)/float2(16,8),0)*2+1; }''',
        {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': 0}},
        {'Output': pack_values(r[1], 128, [[v * 2 + 1 for v in a] for a in values])},
        count=128,
        elements=[16, 8, 1],
    )
    for dtype, hlsl, components, profile in [
        ('float16', 'vector<float16_t,2>', 2, 'cs_6_2'),
        ('uint16', 'vector<uint16_t,2>', 2, 'cs_6_2'),
        ('float64', 'double', 1, 'cs_6_0'),
        ('uint64', 'uint64_t', 1, 'cs_6_0'),
    ]:
        r = [
            buffer('Input', 'srv', dtype=dtype, components=components),
            buffer('Output', 'uav', dtype=dtype, components=components),
        ]
        values = [
            [i * 0.25, i * 0.125]
            if dtype == 'float16'
            else [i, i + 1]
            if components == 2
            else i * 0.25
            if dtype == 'float64'
            else i
            for i in range(65)
        ]
        expected = [[v * 2 + 1 for v in a] if isinstance(a, list) else a * 2 + 1 for a in values]
        shader = f"""StructuredBuffer<{hlsl} > Input:register(t0); RWStructuredBuffer<{hlsl} > Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {{ if(id.x<65) Output[id.x]=Input[id.x]*2+1; }}"""
        make(
            'numeric-' + dtype,
            r,
            shader,
            {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': 0}},
            {'Output': pack_values(r[1], 65, expected)},
        )
        result[-1][1]['source']['profile'] = profile
        result[-1][1]['constraints']['allow_precision_change'] = True
        if dtype in ('float16', 'uint16'):
            result[-1][1]['source']['options'].append('-enable-16bit-types')
    r = [buffer('Input', 'srv', components=3, dtype='float32'), buffer('Output', 'uav', components=3, dtype='float32')]
    values = [[i * 0.25, i * -0.25, 1.0] for i in range(65)]
    make(
        'float3',
        r,
        """StructuredBuffer<float3> Input:register(t0); RWStructuredBuffer<float3> Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<65) Output[id.x]=Input[id.x]*2+1; }""",
        {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': 0}},
        {'Output': pack_values(r[1], 65, [[v * 2 + 1 for v in a] for a in values])},
    )
    return result


def write_demo(root=None):
    root = root or ROOT / 'app/demo/resources'
    for name, project, shader, expected in scenarios():
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'shader.hlsl').write_text(shader + '\n', encoding='utf8')
        for output, bytes in expected.items():
            (directory / (output + '.expected.bin')).write_bytes(bytes)
        (directory / 'correct.hlsl').write_text(
            shader + '\n// Semantics-preserving identity candidate for contract validation.\n', encoding='utf8'
        )
        for backend in ('d3d12', 'vulkan'):
            write_json(directory / f'project.{backend}.cysf.json', {**project, 'backend': backend})
    print(root)


if __name__ == '__main__':
    write_demo()
