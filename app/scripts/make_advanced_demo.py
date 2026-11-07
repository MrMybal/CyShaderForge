"""Bounded descriptors and persistent compute-pass fixtures, with CPU oracles."""

import copy
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values


def base(name):
    return {
        'schemaVersion': 2,
        'name': name,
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
            'cases': ['n257-i2'],
            'warmup': 2,
            'repetitions': 9,
            'rounds': 2,
            'max_cv': 0.2,
            'min_gain': 0.03,
        },
    }


def save(name, p, shader, correct=None, extra=None, incorrect=None):
    folder = ROOT / 'app/demo/advanced' / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'shader.hlsl').write_text(shader, encoding='utf8')
    (folder / 'correct.hlsl').write_text(correct or shader.replace('numthreads(64,', 'numthreads(32,'), encoding='utf8')
    (folder / 'incorrect.hlsl').write_text(incorrect or shader.replace(' + 7', ' + 9'), encoding='utf8')
    for file, text in (extra or {}).items():
        (folder / file).write_text(text, encoding='utf8')
    for backend in ('d3d12', 'vulkan'):
        write_json(folder / f'project.{backend}.cysf.json', {**p, 'backend': backend})


def arrays():
    for texture in (False, True):
        name = 'descriptor-textures' if texture else 'descriptor-buffers'
        p = base(name)

        def member(name, kind, register, index, size, **kw):
            return {
                'name': name,
                'kind': kind,
                'register': register,
                'space': 1,
                'type': 'structured_buffer',
                'dtype': 'uint32',
                'descriptor_array': {'size': size, 'index': index},
                **kw,
            }

        p['resources'] = [member(f'Input{i}', 'srv', 0, i, 3) for i in range(3)] + [
            member(f'Output{i}', 'uav', 0, i, 2) for i in range(2)
        ]
        if texture:
            for r in p['resources'][:3]:
                r.pop('dtype')
                r.update(type='texture', format='r32_float', dimension='2d', extent=[257, 1, 1])
            for r in p['resources'][3:]:
                r['dtype'] = 'float32'
            p['resources'] += [
                member(f'Sampler{i}', 'sampler', 0, i, 2, type='sampler', filter='point' if i == 0 else 'linear')
                for i in range(2)
            ]
            for r in p['resources'][-2:]:
                r.pop('dtype')
        else:
            p['resources'] += [
                member(f'Params{i}', 'cbv', 2, i, 2, type='constant_buffer', byte_size=16) for i in range(2)
            ]
            for r in p['resources'][-2:]:
                r.pop('dtype')
        folder = ROOT / 'app/demo/advanced' / name
        folder.mkdir(parents=True, exist_ok=True)
        for n, which in [(1, 0), (63, 1), (65, 2), (257, 2)]:
            fixtures = {}
            expected = {}
            for r in p['resources']:
                if r['kind'] == 'sampler':
                    continue
                if r['kind'] == 'cbv':
                    fixtures[r['name']] = {'values': [r['descriptor_array']['index'] + 3, 0, 0, 0]}
                elif r['kind'] == 'srv':
                    fixtures[r['name']] = {
                        'values': [j + r['descriptor_array']['index'] * 100 for j in range(257 if texture else n)]
                    }
                else:
                    fixtures[r['name']] = {'generator': 'fill', 'value': 0}
                    offset = r['descriptor_array']['index']
                    values = [(j + which * 100) * (1 if texture else (3 + (which % 2))) + 7 + offset for j in range(n)]
                    file = f'{r["name"]}-{n}-{which}.expected.bin'
                    (folder / file).write_bytes(pack_values(r, n, values))
                    expected[r['name']] = file
            p['tests'].append(
                {
                    'id': f'n{n}-i{which}',
                    'count': n,
                    'constants': [n, which, which % 2, 0],
                    'buffers': fixtures,
                    'expected': expected,
                }
            )
        shader = 'cbuffer Root:register(b0) { uint Count; uint Which; uint Param; uint Reserved; }\n'
        if texture:
            shader += 'Texture2D<float> Inputs[3]:register(t0,space1); SamplerState States[2]:register(s0,space1); RWStructuredBuffer<float> Outputs[2]:register(u0,space1);\n'
            expression = 'Inputs[Which].SampleLevel(States[Param],float2((id.x+.5)/257.,.5),0)'
        else:
            shader += 'struct Params { uint factor; uint3 pad; }; ConstantBuffer<Params> Parameters[2]:register(b2,space1);\nStructuredBuffer<uint> Inputs[3]:register(t0,space1); RWStructuredBuffer<uint> Outputs[2]:register(u0,space1);\n'
            expression = 'Inputs[Which][id.x]*Parameters[Param].factor'
        shader += f'[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {{ if(id.x>=Count) return; Outputs[0][id.x]={expression} + 7; Outputs[1][id.x]=Outputs[0][id.x]+1; }}\n'
        save(name, p, shader)


def sequences():
    for texture in (False, True):
        name = 'sequence-texture' if texture else 'sequence-buffer'
        p = base(name)
        p['benchmark']['cases'] = ['n257']
        p['resources'] = [
            {'name': n, 'kind': kind, 'register': reg, 'type': 'structured_buffer', 'dtype': 'uint32'}
            for n, kind, reg in [('Input', 'srv', 0), ('Scratch', 'uav', 0), ('Output', 'uav', 1)]
        ]
        if texture:
            p['resources'][1].pop('dtype')
            p['resources'][1].update(type='texture', dimension='2d', format='r32_uint', extent=[257, 1, 1])
        header = 'cbuffer Root:register(b0) { uint Count; uint3 Reserved; }\nStructuredBuffer<uint> Input:register(t0); RWStructuredBuffer<uint> Output:register(u1);\n'
        header += (
            'RWTexture2D<uint> Scratch:register(u0);\n'
            if texture
            else 'RWStructuredBuffer<uint> Scratch:register(u0);\n'
        )
        index = 'uint2(id.x,0)' if texture else 'id.x'
        first = (
            header
            + f'[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {{ if(id.x<Count) Scratch[{index}]+=Input[id.x]*3 + 7; }}\n'
        )
        middle = (
            header
            + f'[numthreads(32,1,1)] void middle(uint3 id:SV_DispatchThreadID) {{ if(id.x<Count) Scratch[{index}]+=5; }}\n'
        )
        final = (
            header
            + f'[numthreads(16,1,1)] void finish(uint3 id:SV_DispatchThreadID) {{ if(id.x<Count) Output[id.x]=Scratch[{index}]*2+Input[Count-1-id.x]; }}\n'
        )
        p['pipeline'] = {
            'type': 'compute_sequence',
            'selected_pass': 'prepare',
            'passes': [
                {'name': 'prepare'},
                {
                    'name': 'adjust',
                    'groups': [9, 1, 1],
                    'source': {**p['source'], 'file': 'adjust.hlsl', 'entry': 'middle'},
                },
                {
                    'name': 'finish',
                    'elements': [257, 1, 1],
                    'source': {**p['source'], 'file': 'finish.hlsl', 'entry': 'finish'},
                },
            ],
        }
        folder = ROOT / 'app/demo/advanced' / name
        folder.mkdir(parents=True, exist_ok=True)
        for n in (1, 63, 65, 257):
            expected = {}
            fixtures = {
                'Input': {'values': list(range(n))},
                'Scratch': {'generator': 'fill', 'value': 11},
                'Output': {'generator': 'fill', 'value': 0},
            }
            scratch = [11 + i * 3 + 7 + 5 if i < n else 11 for i in range(257 if texture else n)]
            for r, values in [
                (p['resources'][1], scratch),
                (p['resources'][2], [(11 + i * 3 + 7 + 5) * 2 + n - 1 - i for i in range(n)]),
            ]:
                file = f'{r["name"]}-{n}.expected.bin'
                (folder / file).write_bytes(pack_values(r, len(values), values))
                expected[r['name']] = file
            p['tests'].append(
                {'id': f'n{n}', 'count': n, 'constants': [n, 0, 0, 0], 'buffers': fixtures, 'expected': expected}
            )
        save(name, p, first, extra={'adjust.hlsl': middle, 'finish.hlsl': final})


def ray_query():
    """CPU Moller-Trumbore oracle, independent of either GPU acceleration builder."""

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def sub(a, b):
        return [x - y for x, y in zip(a, b)]

    def cross(a, b):
        return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

    vertices = [
        [-1.0, -1.0, z] if i == 0 else [1.0, -1.0, z] if i == 1 else [0.0, 1.0, z] for z in (2.0, 4.0) for i in range(3)
    ]
    transforms = [
        {'transform': [1, 0, 0, x, 0, 1, 0, 0, 0, 0, 1, z], 'id': i, 'mask': m}
        for x, z, i, m in [(0, 0, 7, 1), (4, 1, 12, 2), (8, 0, 29, 0)]
    ]
    p = base('ray-query')
    p['source']['profile'] = 'cs_6_5'
    p['benchmark']['cases'] = ['n65-mask3']
    p['comparison']['absolute'] = 1e-5
    ray_fields = [
        {'name': n, 'dtype': 'float32', 'components': c, 'offset': o}
        for n, c, o in [('origin', 3, 0), ('tmin', 1, 12), ('direction', 3, 16), ('tmax', 1, 28)]
    ]
    result_fields = [
        {'name': n, 'dtype': d, 'offset': o}
        for n, d, o in [
            ('hit', 'uint32', 0),
            ('instance', 'uint32', 4),
            ('primitive', 'uint32', 8),
            ('distance', 'float32', 12),
        ]
    ]
    p['resources'] = [
        {
            'name': 'Scene',
            'type': 'acceleration_structure',
            'kind': 'srv',
            'register': 0,
            'space': 1,
            'dtype': 'float32',
            'components': 3,
            'count': 6,
            'instances': transforms,
        },
        {
            'name': 'Rays',
            'type': 'structured_buffer',
            'kind': 'srv',
            'register': 1,
            'space': 1,
            'dtype': 'struct',
            'stride': 32,
            'fields': ray_fields,
        },
        {
            'name': 'Output',
            'type': 'structured_buffer',
            'kind': 'uav',
            'register': 0,
            'dtype': 'struct',
            'stride': 16,
            'fields': result_fields,
        },
    ]
    folder = ROOT / 'app/demo/advanced/ray-query'
    folder.mkdir(parents=True, exist_ok=True)
    ray_templates = [
        ([0, 0, 0], [0, 0, 1], 0, 10),
        ([4, 0, 0], [0, 0, 1], 0, 10),
        ([2, 0, 0], [0, 0, 1], 0, 10),
        ([0, 0, 0], [0, 0, 1], 0, 1),
        ([0, 0, 0], [0, 0, 1], 2.5, 10),
        ([0, 0, 6], [0, 0, -1], 0, 10),
        ([8, 0, 0], [0, 0, 1], 0, 10),
        ([0.125, -0.25, 0], [0, 0, 1], 0, 10),
    ]
    for n, mask in [(1, 1), (8, 0), (8, 1), (8, 2), (8, 3), (65, 3)]:
        rays = [
            dict(zip(('origin', 'direction', 'tmin', 'tmax'), ray_templates[i % len(ray_templates)])) for i in range(n)
        ]
        results = []
        for ray in rays:
            best = {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': -1.0}
            closest = ray['tmax']
            for instance in transforms:
                if not (mask & instance['mask']):
                    continue
                t = instance['transform']
                world = [[dot(t[row * 4 : row * 4 + 3], v) + t[row * 4 + 3] for row in range(3)] for v in vertices]
                for primitive in range(len(world) // 3):
                    a, b, c = world[primitive * 3 : primitive * 3 + 3]
                    e1 = sub(b, a)
                    e2 = sub(c, a)
                    h = cross(ray['direction'], e2)
                    det = dot(e1, h)
                    if abs(det) < 1e-12:
                        continue
                    s = sub(ray['origin'], a)
                    u = dot(s, h) / det
                    q = cross(s, e1)
                    v = dot(ray['direction'], q) / det
                    distance = dot(e2, q) / det
                    if u >= 0 and v >= 0 and u + v <= 1 and ray['tmin'] <= distance <= closest:
                        best = {'hit': 1, 'instance': instance['id'], 'primitive': primitive, 'distance': distance}
                        closest = distance
            results.append(best)
        file = f'n{n}-mask{mask}.expected.bin'
        (folder / file).write_bytes(pack_values(p['resources'][-1], n, results))
        p['tests'].append(
            {
                'id': f'n{n}-mask{mask}',
                'count': n,
                'constants': [n, mask, 0, 0],
                'buffers': {
                    'Scene': {'values': vertices},
                    'Rays': {'values': rays},
                    'Output': {'generator': 'fill', 'value': {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': 0}},
                },
                'expected': {'Output': file},
            }
        )
    shader = '''cbuffer Root:register(b0) { uint Count; uint Mask; uint2 Reserved; }
RaytracingAccelerationStructure Scene:register(t0,space1);
struct Ray { float3 origin; float tmin; float3 direction; float tmax; };
struct Result { uint hit; uint instance; uint primitive; float distance; };
StructuredBuffer<Ray> Rays:register(t1,space1); RWStructuredBuffer<Result> Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {
 if(id.x>=Count) return; Ray input=Rays[id.x]; RayDesc ray;
 ray.Origin=input.origin; ray.Direction=input.direction; ray.TMin=input.tmin; ray.TMax=input.tmax;
 RayQuery<RAY_FLAG_FORCE_OPAQUE> query; query.TraceRayInline(Scene,RAY_FLAG_NONE,Mask,ray);
 while(query.Proceed()) {}
 Result r; r.hit=0; r.instance=0; r.primitive=0; r.distance=-1;
 if(query.CommittedStatus()==COMMITTED_TRIANGLE_HIT) { r.hit=1; r.instance=query.CommittedInstanceID(); r.primitive=query.CommittedPrimitiveIndex(); r.distance=query.CommittedRayT(); }
 Output[id.x]=r;
}
'''
    save('ray-query', p, shader, incorrect=shader.replace('r.hit=1;', 'r.hit=0;'))


if __name__ == '__main__':
    arrays()
    sequences()
    ray_query()
