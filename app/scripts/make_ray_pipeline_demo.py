"""Six selected ray stages, three pipelines and independent analytic CPU oracles."""

import copy
import math
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values

try:
    from .make_advanced_demo import base
except ImportError:
    from make_advanced_demo import base

COMMON = '''cbuffer Root:register(b0) { uint Count; uint Mask; uint2 Reserved; }
RaytracingAccelerationStructure Scene:register(t0,space1);
struct Ray { float3 origin; float tmin; float3 direction; float tmax; };
struct Result { uint hit; uint instance; uint primitive; float distance; };
struct CallData { uint tag; };
StructuredBuffer<Ray> Rays:register(t1,space1);
RWStructuredBuffer<Result> Output:register(u0);
'''
RGEN = '''[shader("raygeneration")] void RayGeneration() {
 uint3 index=DispatchRaysIndex(), dimensions=DispatchRaysDimensions();
 uint i=index.x+dimensions.x*(index.y+dimensions.y*index.z); if(i>=Count) return;
 Ray input=Rays[i]; RayDesc ray; ray.Origin=input.origin; ray.Direction=input.direction;
 ray.TMin=input.tmin; ray.TMax=input.tmax;
 Result r; r.hit=0; r.instance=0; r.primitive=0; r.distance=-1;
 TraceRay(Scene,RAY_FLAG_NONE,Mask,0,0,0,ray,r);
 CALLABLE
 Output[i]=r;
}
'''
MISS = '''[shader("miss")] void Miss(inout Result r) { r.hit=0; r.instance=0; r.primitive=0; r.distance=-1; }
'''
CHIT = '''[shader("closesthit")] void ClosestHit(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=1; r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
'''
AHIT = '''[shader("anyhit")] void AnyHit(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 if(PrimitiveIndex()==0) IgnoreHit();
}
'''
CALLABLE = '''[shader("callable")] void Callable(inout CallData data) { data.tag=data.tag + 7; }
'''
INTERSECTION = '''StructuredBuffer<float4> Spheres:register(t2,space1);
[shader("intersection")] void Intersection() {
 float4 sphere=Spheres[PrimitiveIndex()]; float3 o=ObjectRayOrigin()-sphere.xyz, d=ObjectRayDirection();
 float a=dot(d,d), b=dot(o,d), c=dot(o,o)-sphere.w*sphere.w, delta=b*b-a*c;
 if(delta<0) return; float root=sqrt(delta); float t=(-b-root)/a;
 if(t<RayTMin()) t=(-b+root)/a;
 if(t>=RayTMin() && t<=RayTCurrent()) { BuiltInTriangleIntersectionAttributes attr; attr.barycentrics=float2(0,0); ReportHit(t,1,attr); }
}
'''
STAGES = {
    'raygeneration': ('RayGeneration', RGEN),
    'miss': ('Miss', MISS),
    'closesthit': ('ClosestHit', CHIT),
    'anyhit': ('AnyHit', AHIT),
    'callable': ('Callable', CALLABLE),
    'intersection': ('Intersection', INTERSECTION),
}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sub(a, b):
    return [x - y for x, y in zip(a, b)]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def create(selected):
    advanced = selected in ('anyhit', 'callable')
    procedural = selected == 'intersection'
    p = base('ray-' + selected)
    p['comparison']['absolute'] = 1e-4
    p['constraints']['allow_thread_group_change'] = False
    p['benchmark']['cases'] = ['n65-mask3']
    p['benchmark']['repetitions'] = 7
    kinds = (
        ['raygeneration', 'miss', 'closesthit']
        + (['anyhit', 'callable'] if advanced else [])
        + (['intersection'] if procedural else [])
    )
    entries = {
        k: {
            'file': f'{k}.hlsl',
            'entry': STAGES[k][0],
            'stage': k,
            'profile': 'lib_6_3',
            'options': ['-O3'],
            'dependencies': ['common.hlsli'],
        }
        for k in kinds
    }
    p['source'] = entries[selected]
    p['pipeline'] = {
        'type': 'raytracing',
        'stages': {k: v for k, v in entries.items() if k != selected},
        'payload_bytes': 16,
        'attribute_bytes': 8,
        'max_recursion': 1,
    }
    transforms = [
        {'transform': [1, 0, 0, x, 0, 1, 0, 0, 0, 0, 1, z], 'id': i, 'mask': m}
        for x, z, i, m in [(0, 0, 7, 1), (4, 1, 12, 2), (8, 0, 29, 0)]
    ]
    ray_fields = [
        {'name': n, 'dtype': 'float32', 'components': c, 'offset': o}
        for n, c, o in [('origin', 3, 0), ('tmin', 1, 12), ('direction', 3, 16), ('tmax', 1, 28)]
    ]
    fields = [
        {'name': n, 'dtype': d, 'offset': o}
        for n, d, o in [
            ('hit', 'uint32', 0),
            ('instance', 'uint32', 4),
            ('primitive', 'uint32', 8),
            ('distance', 'float32', 12),
        ]
    ]
    vertices = [[-1, -1, z] if i == 0 else [1, -1, z] if i == 1 else [0, 1, z] for z in (2, 4) for i in range(3)]
    spheres = [[0, 0, 2, 0.5], [0, 0, 4, 0.5]]
    boxes = [
        [c[i] - r for i in range(3)] if side == 0 else [c[i] + r for i in range(3)]
        for *c, r in spheres
        for side in (0, 1)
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
            'count': 4 if procedural else 6,
            'geometry': 'aabbs' if procedural else 'triangles',
            'opaque': not advanced,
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
            'fields': fields,
        },
    ]
    if procedural:
        p['resources'].append(
            {
                'name': 'Spheres',
                'type': 'structured_buffer',
                'kind': 'srv',
                'register': 2,
                'space': 1,
                'dtype': 'float32',
                'components': 4,
                'count': 2,
            }
        )
    folder = ROOT / 'app/demo/ray-pipelines' / selected
    folder.mkdir(parents=True, exist_ok=True)
    templates = [
        ([0, 0, 0], [0, 0, 1], 0, 10),
        ([4, 0, 0], [0, 0, 1], 0, 10),
        ([2, 0, 0], [0, 0, 1], 0, 10),
        ([0, 0, 0], [0, 0, 1], 0, 1),
        ([0, 0, 2], [0, 0, 1], 0.1, 10),
        ([0, 0, 6], [0, 0, -1], 0, 10),
        ([8, 0, 0], [0, 0, 1], 0, 10),
        ([0.125, -0.25, 0], [0, 0, 1], 0, 10),
    ]
    for n, mask, domain in [
        (1, 1, [1, 1, 1]),
        (8, 0, [4, 2, 1]),
        (8, 1, [2, 2, 2]),
        (8, 2, [8, 1, 1]),
        (8, 3, [4, 2, 1]),
        (65, 3, [5, 3, 5]),
    ]:
        rays = [dict(zip(('origin', 'direction', 'tmin', 'tmax'), templates[i % len(templates)])) for i in range(n)]
        results = []
        for ray in rays:
            best = {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': -1.0}
            closest = ray['tmax']
            for instance in transforms:
                if not (mask & instance['mask']):
                    continue
                transform = instance['transform']
                shift = [transform[3], transform[7], transform[11]]
                for primitive in range(2):
                    if advanced and primitive == 0:
                        continue
                    if procedural:
                        sphere = spheres[primitive]
                        center = [sphere[i] + shift[i] for i in range(3)]
                        o = sub(ray['origin'], center)
                        d = ray['direction']
                        a = dot(d, d)
                        b = dot(o, d)
                        c = dot(o, o) - sphere[3] ** 2
                        delta = b * b - a * c
                        if delta < 0:
                            continue
                        candidates = [(-b - math.sqrt(delta)) / a, (-b + math.sqrt(delta)) / a]
                        valid = [t for t in candidates if ray['tmin'] <= t <= closest]
                        if not valid:
                            continue
                        distance = min(valid)
                    else:
                        a, b, c = [
                            [v[i] + shift[i] for i in range(3)] for v in vertices[primitive * 3 : primitive * 3 + 3]
                        ]
                        e1 = sub(b, a)
                        e2 = sub(c, a)
                        h = cross(ray['direction'], e2)
                        determinant = dot(e1, h)
                        if abs(determinant) < 1e-12:
                            continue
                        offset = sub(ray['origin'], a)
                        u = dot(offset, h) / determinant
                        q = cross(offset, e1)
                        v = dot(ray['direction'], q) / determinant
                        distance = dot(e2, q) / determinant
                        if not (u >= 0 and v >= 0 and u + v <= 1 and ray['tmin'] <= distance <= closest):
                            continue
                    best = {'hit': 1, 'instance': instance['id'], 'primitive': primitive, 'distance': distance}
                    closest = distance
            if advanced:
                best['hit'] += 7
            results.append(best)
        file = f'n{n}-mask{mask}.expected.bin'
        (folder / file).write_bytes(pack_values(p['resources'][2], n, results))
        fixtures = {
            'Scene': {'values': boxes if procedural else vertices},
            'Rays': {'values': rays},
            'Output': {'generator': 'fill', 'value': {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': 0}},
        }
        if procedural:
            fixtures['Spheres'] = {'values': spheres}
        p['tests'].append(
            {
                'id': f'n{n}-mask{mask}',
                'count': n,
                'elements': domain,
                'constants': [n, mask, 0, 0],
                'buffers': fixtures,
                'expected': {'Output': file},
            }
        )
    (folder / 'common.hlsli').write_text(COMMON, encoding='utf8')
    for k in kinds:
        code = '#include "common.hlsli"\n' + STAGES[k][1].replace(
            'CALLABLE', 'CallData data; data.tag=0; CallShader(0,data); r.hit+=data.tag;' if advanced else ''
        )
        (folder / f'{k}.hlsl').write_text(code, encoding='utf8')
        if k == selected:
            correct = (
                code.replace('Output[i]=r;', 'Output[i+0]=r;')
                .replace('r.hit=0;', 'r.hit=uint(0);')
                .replace('r.hit=1;', 'r.hit=uint(1);')
                .replace('PrimitiveIndex()==0', '!(PrimitiveIndex()!=0)')
                .replace(' + 7', ' + (3+4)')
                .replace('ReportHit(t,1,attr)', 'ReportHit((t),1,attr)')
            )
            old, new = {
                'raygeneration': ('Output[i]=r;', 'r.hit+=1; Output[i]=r;'),
                'miss': ('r.hit=0;', 'r.hit=4;'),
                'closesthit': ('r.hit=1;', 'r.hit=3;'),
                'anyhit': ('PrimitiveIndex()==0', 'PrimitiveIndex()==1'),
                'callable': (' + 7', ' + 9'),
                'intersection': ('ReportHit(t,1,attr)', 'ReportHit(t+0.25,1,attr)'),
            }[k]
            (folder / 'correct.hlsl').write_text(correct, encoding='utf8')
            (folder / 'incorrect.hlsl').write_text(code.replace(old, new), encoding='utf8')
    for backend in ('d3d12', 'vulkan'):
        write_json(folder / f'project.{backend}.cysf.json', {**p, 'backend': backend})


if __name__ == '__main__':
    for stage in STAGES:
        create(stage)
