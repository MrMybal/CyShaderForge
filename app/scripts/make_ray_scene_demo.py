"""Indexed geometry and multiple shader records, with independent CPU triangle oracles."""

import copy
import json
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.resources import pack_values

try:
    from .make_ray_pipeline_demo import COMMON, RGEN, MISS, CHIT, dot, sub, cross
except ImportError:
    from make_ray_pipeline_demo import COMMON, RGEN, MISS, CHIT, dot, sub, cross

LOCAL = '''
#ifdef __spirv__
[[vk::shader_record_ext]]
#endif
cbuffer LocalData:register(b31,space7) { uint LocalTag; uint LocalSalt; uint LocalThird; uint LocalFourth; }
uint LocalValue() { return LocalTag+2*LocalSalt+3*LocalThird+5*LocalFourth; }
'''


def oracle(vertices, indices, instances, ray, mask):
    best = {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': -1.0}
    nearest = ray['tmax']
    chosen = None
    for instance in instances:
        if not mask & instance['mask']:
            continue
        t = instance['transform']
        world = [[dot(t[row * 4 : row * 4 + 3], v) + t[row * 4 + 3] for row in range(3)] for v in vertices]
        for primitive in range(len(indices) // 3):
            a, b, c = [world[j] for j in indices[primitive * 3 : primitive * 3 + 3]]
            e1 = sub(b, a)
            e2 = sub(c, a)
            h = cross(ray['direction'], e2)
            det = dot(e1, h)
            if abs(det) < 1e-12:
                continue
            offset = sub(ray['origin'], a)
            u = dot(offset, h) / det
            q = cross(offset, e1)
            v = dot(ray['direction'], q) / det
            distance = dot(e2, q) / det
            if u >= 0 and v >= 0 and u + v <= 1 and ray['tmin'] <= distance <= nearest:
                nearest = distance
                best = {'hit': 1, 'instance': instance['id'], 'primitive': primitive, 'distance': distance}
                chosen = instance
    return best, chosen


def create(name):
    indexed = name.startswith('indexed-')
    local = name == 'record-data'
    multiple = not indexed
    original = ROOT / 'app/demo/ray-pipelines/raygeneration'
    p = json.loads((original / 'project.d3d12.cysf.json').read_text(encoding='utf8'))
    p['name'] = name
    p['benchmark'].update(cases=['n65-mask7-q1' if multiple else 'n65-mask3'], warmup=2, repetitions=7, rounds=2)
    folder = ROOT / 'app/demo/ray-scenes' / name
    folder.mkdir(parents=True, exist_ok=True)
    scene = p['resources'][0]
    instances = scene['instances']
    vertices = (
        [[-1, -1, 2], [1, -1, 2], [1, 1, 2], [-1, 1, 2]]
        if indexed
        else [[-1, -1, z] if j == 0 else [1, -1, z] if j == 1 else [0, 1, z] for z in (2, 4) for j in range(3)]
    )
    indices = [0, 1, 2, 0, 2, 3] if indexed else list(range(6))
    scene['count'] = len(vertices)
    header = COMMON.replace('uint2 Reserved', 'uint Which; uint Reserved') + (LOCAL if local else '')
    sources = {
        'raygeneration': ('raygeneration', 'RayGeneration', RGEN.replace('CALLABLE', '')),
        'miss': ('miss', 'Miss', MISS),
        'closesthit': ('closesthit', 'ClosestHit', CHIT),
    }
    if indexed:
        scene['indices'] = 'Indices'
        p['resources'].append(
            {
                'name': 'Indices',
                'type': 'index_buffer',
                'kind': 'index',
                'register': 0,
                'dtype': 'uint16' if name == 'indexed-uint16' else 'uint32',
                'count': 6,
            }
        )
        p['source'] = dict(p['source'])
        p['source']['file'] = 'raygeneration.hlsl'
    else:
        instances[2]['mask'] = 4
        for i, instance in enumerate(instances):
            instance['sbt_offset'] = i * 2

        # Six hit records reuse the two hit groups; the masked-out instance still has a valid offset.
        def record(shader, tag):
            return {'shader': shader, **({'constants': [tag, tag + 1, tag + 2, tag + 3]} if local else {})}

        def hit(group, tag):
            return {'group': group, **({'constants': [tag, tag + 1, tag + 2, tag + 3]} if local else {})}

        gen = RGEN.replace(
            'TraceRay(Scene,RAY_FLAG_NONE,Mask,0,0,0,ray,r);',
            'uint rayType=Which&1; TraceRay(Scene,RAY_FLAG_NONE,Mask,rayType,0,rayType,ray,r);',
        )
        gen = gen.replace(
            'CALLABLE',
            'CallData data; data.tag=0; CallShader(rayType,data); r.hit+=data.tag;'
            + (' r.hit+=LocalValue();' if local else ''),
        )
        sources = {'generate': ('raygeneration', 'RayGeneration', gen)}
        for label, base in [('A', 1), ('B', 2)]:
            sources['closest' + label] = (
                'closesthit',
                'Closest' + label,
                CHIT.replace('ClosestHit', 'Closest' + label).replace(
                    'r.hit=1;', f'r.hit={base}' + ('+LocalValue()' if local else '') + ';'
                ),
            )
            sources['miss' + label] = (
                'miss',
                'Miss' + label,
                MISS.replace('void Miss', 'void Miss' + label).replace(
                    'r.hit=0;', f'r.hit={10 * base}' + ('+LocalValue()' if local else '') + ';'
                ),
            )
            sources['call' + label] = (
                'callable',
                'Call' + label,
                f'[shader("callable")] void Call{label}(inout CallData data) {{ data.tag={7 if label == "A" else 11}'
                + ('+LocalValue()' if local else '')
                + '; }\n',
            )
        declarations = {
            key: {
                'file': key + '.hlsl',
                'entry': entry,
                'stage': kind,
                'profile': 'lib_6_3',
                'options': ['-O3'],
                'dependencies': ['common.hlsli'],
            }
            for key, (kind, entry, code) in sources.items()
        }
        selected = 'closestB'
        p['source'] = declarations[selected]
        p['pipeline'] = {
            'type': 'raytracing',
            'selected_shader': selected,
            'shaders': {k: v for k, v in declarations.items() if k != selected},
            'payload_bytes': 16,
            'attribute_bytes': 8,
            'max_recursion': 1,
            'tables': {
                'raygeneration': record('generate', 90),
                'miss': [record('missA', 50), record('missB', 60)],
                'hit_groups': [
                    {'name': 'surfaceA', 'closesthit': 'closestA'},
                    {'name': 'surfaceB', 'closesthit': 'closestB'},
                ],
                'hit': [hit('surfaceA' if i % 2 == 0 else 'surfaceB', 10 + 10 * i) for i in range(6)],
                'callable': [record('callA', 70), record('callB', 80)],
            },
        }
        if local:
            p['pipeline']['local_constants'] = {'register': 31, 'space': 7, 'count': 4}
    (folder / 'common.hlsli').write_text(header, encoding='utf8')
    for key, (kind, entry, body) in sources.items():
        (folder / (key + '.hlsl')).write_text('#include "common.hlsli"\n' + body, encoding='utf8')
    code = (folder / p['source']['file']).read_text(encoding='utf8')
    if indexed:
        correct = code.replace('Output[i]=r;', 'Output[i+0]=r;')
        incorrect = code.replace('Output[i]=r;', 'r.hit+=1; Output[i]=r;')
    else:
        correct = code.replace('r.hit=2', 'r.hit=uint(2)')
        incorrect = code.replace('r.hit=2', 'r.hit=3')
    (folder / 'correct.hlsl').write_text(correct, encoding='utf8')
    (folder / 'incorrect.hlsl').write_text(incorrect, encoding='utf8')
    templates = [
        ([0.25, -0.125, 0], [0, 0, 1], 0, 10),
        ([4.25, -0.125, 0], [0, 0, 1], 0, 10),
        ([2, 0, 0], [0, 0, 1], 0, 10),
        ([0, 0, 0], [0, 0, 1], 0, 1),
        ([0, 0, 0], [0, 0, 1], 2.5, 10),
        ([-0.25, 0.125, 6], [0, 0, -1], 0, 10),
        ([8, 0, 0], [0, 0, 1], 0, 10),
        ([-0.25, 0.125, 0], [0, 0, 1], 0, 10),
    ]
    p['tests'] = []

    def value(record):
        return sum(v * w for v, w in zip(record.get('constants', []), [1, 2, 3, 5]))

    for n, mask in [(1, 1), (8, 0), (8, 1), (8, 2), (8, 3), (65, 7 if multiple else 3)]:
        for which in (0, 1) if multiple else (0,):
            rays = [dict(zip(('origin', 'direction', 'tmin', 'tmax'), templates[i % 8])) for i in range(n)]
            expected = []
            for ray in rays:
                result, instance = oracle(vertices, indices, instances, ray, mask)
                if multiple:
                    tables = p['pipeline']['tables']
                    if instance:
                        result['hit'] = 1 + which + value(tables['hit'][instance['sbt_offset'] + which])
                    else:
                        result['hit'] = (which + 1) * 10 + value(tables['miss'][which])
                    result['hit'] += (
                        (7 if which == 0 else 11) + value(tables['callable'][which]) + value(tables['raygeneration'])
                    )
                expected.append(result)
            case_id = f'n{n}-mask{mask}' + (f'-q{which}' if multiple else '')
            file = case_id + '.expected.bin'
            (folder / file).write_bytes(pack_values(p['resources'][2], n, expected))
            fixtures = {
                'Scene': {'values': vertices},
                'Rays': {'values': rays},
                'Output': {'generator': 'fill', 'value': {'hit': 0, 'instance': 0, 'primitive': 0, 'distance': 0}},
            }
            if indexed:
                fixtures['Indices'] = {'values': indices}
            p['tests'].append(
                {
                    'id': case_id,
                    'count': n,
                    'elements': [5, 3, 5] if n == 65 else [n, 1, 1],
                    'constants': [n, mask, which, 0],
                    'buffers': fixtures,
                    'expected': {'Output': file},
                }
            )
    for backend in ('d3d12', 'vulkan'):
        write_json(folder / f'project.{backend}.cysf.json', {**p, 'backend': backend})


SCENES = ['indexed-uint16', 'indexed-uint32', 'multi-record', 'record-data']
if __name__ == '__main__':
    for name in SCENES:
        create(name)
