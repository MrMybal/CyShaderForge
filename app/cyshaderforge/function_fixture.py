"""Generate batched numeric function fixtures; textures/derivatives need pixel fixtures."""

import json
from pathlib import Path
import random
import re
import struct
from .hlsl_functions import analyze
from .project import load_project, write_json, _hlsl_code_only, _precision_uses, _approximate_calls

NUMERIC = r'(?:float|half|min16float|int|uint|bool)(?:[1-4](?:x[1-4])?)?'


def shape(kind):
    m = re.fullmatch(r'(float|half|min16float|int|uint|bool)([1-4])?(?:x([1-4]))?', kind)
    if not m:
        raise ValueError('Only numeric scalar/vector/matrix function parameters are automatic')
    return m[1], int(m[2] or 1), int(m[3] or 0)


def prepare(source, function_id, destination, *, rows=1024, seed=755031, domains=None):
    if type(rows) is not int or not 1 <= rows <= 4096:
        raise ValueError('Choose 1..4096 batched function input rows')
    domains = domains or {}
    file = Path(source).resolve()
    target = Path(destination).resolve()
    if target.exists():
        raise ValueError('Choose a new function fixture destination')
    if file.stat().st_size > 2 * 1024**2:
        raise ValueError('Function source exceeds 2 MiB')
    code = file.read_text(encoding='utf-8-sig')
    analysis = analyze(code)
    matches = [f for f in analysis['functions'] if f['exact_id'] == function_id]
    if len(matches) != 1:
        raise ValueError('Select one unambiguous function ID')
    f = matches[0]
    signature = re.sub(r'\s+', ' ', f['signature']).strip()
    match = re.fullmatch(r'(?:inline |static )*(' + NUMERIC + r')\s+(\w+)\s*\((.*)\)', signature)
    if not match:
        raise ValueError(
            'This function needs an explicit resource/struct/stage fixture; its numeric signature is not automatic'
        )
    result_type, name, args = match.groups()
    params = []
    for part in args.split(',') if args.strip() else []:
        m = re.fullmatch(r'\s*((?:(?:const|in|out|inout)\s+)*)(' + NUMERIC + r')\s+(\w+)\s*', part)
        if not m:
            raise ValueError('A parameter requires an explicit struct/resource/array fixture')
        params.append({'qualifiers': m[1].split(), 'type': m[2], 'name': m[3]})
    if len(params) > 16:
        raise ValueError('Function fixture accepts at most 16 numeric parameters')
    if set(domains) - {p['name'] for p in params}:
        raise ValueError('Input domain names do not match function parameters')
    calls = []
    setup = []
    slots = 0
    for i, p in enumerate(params):
        base, size, cols = shape(p['type'])
        p.update(base=base, size=size, cols=cols, slot=slots)
        count = size if cols else 1
        chunks = []
        for row in range(count):
            bits = f'CysfInput[id*{sum((shape(q["type"])[1] if shape(q["type"])[2] else 1) for q in params)}+{slots + row}]'
            raw = (
                bits
                if base == 'uint'
                else f'asint({bits})'
                if base == 'int'
                else f'({bits} != 0)'
                if base == 'bool'
                else f'asfloat({bits})'
            )
            width = cols if cols else size
            chunks.append(raw + '.' + 'xyzw'[:width])
        setup.append(p['type'] + f' a{i} = ' + p['type'] + '(' + ','.join(chunks) + ');')
        calls.append('a' + str(i))
        slots += count
    input_slots = max(1, slots)
    result_slots = []

    def output(value, kind):
        base, size, cols = shape(kind)
        for row in range(size if cols else 1):
            item = value + ('[' + str(row) + ']' if cols else '')
            width = cols if cols else size
            padded = item + (',' + ','.join('0' for _ in range(4 - width)) if width < 4 else '')
            numeric = 'float4(' + padded + ')'
            if base in ('float', 'half', 'min16float'):
                bits = 'asuint(' + numeric + ')'
            elif base == 'int':
                bits = 'asuint(int4(' + padded + '))'
            else:
                bits = 'uint4(' + padded + ')'
            result_slots.append((numeric, bits))

    output('result', result_type)
    for i, p in enumerate(params):
        if 'out' in p['qualifiers'] or 'inout' in p['qualifiers']:
            output('a' + str(i), p['type'])
    selected = set(f['dependency_ids']) | {f['exact_id']}
    funcs = [g for g in analysis['functions'] if g['exact_id'] in selected]
    # Retain source order, plus prototypes for numeric forward/overloaded calls.
    declarations = '\n'.join(g['signature'] + ';' for g in funcs)
    definitions = '\n'.join(code[g['start'] : g['end']] for g in funcs)
    stores = '\n'.join(
        f'CysfValues[id*{len(result_slots)}+{i}]={values}; CysfBits[id*{len(result_slots)}+{i}]={bits};'
        for i, (values, bits) in enumerate(result_slots)
    )
    wrapper = (
        declarations
        + '\n'
        + definitions
        + '\n'
        + '''StructuredBuffer<uint4> CysfInput : register(t0,space1);
RWStructuredBuffer<float4> CysfValues : register(u0,space1);
RWStructuredBuffer<uint4> CysfBits : register(u1,space1);
cbuffer CysfParameters : register(b0) { uint CysfCount; uint3 CysfReserved; };
[numthreads(64,1,1)] void CysfMain(uint3 tid:SV_DispatchThreadID) {
uint id=tid.x; if (id>=CysfCount) return;
'''
        + '\n'.join(setup)
        + '\n'
        + result_type
        + ' result = '
        + name
        + '('
        + ','.join(calls)
        + ');\n'
        + stores
        + '\n}\n'
    )
    rng = random.Random(seed)
    values = []
    for row in range(rows):
        for p in params:
            domain = domains.get(p['name'], {})
            base = p['base']
            low = domain.get('min', 0 if base == 'uint' else -1)
            high = domain.get('max', 4294967295 if base == 'uint' else 1)
            if not isinstance(low, (float, int)) or not isinstance(high, (float, int)) or low > high:
                raise ValueError('Invalid numeric input domain bounds')
            for r in range(p['size'] if p['cols'] else 1):
                width = p['cols'] if p['cols'] else p['size']
                part = []
                for col in range(width):
                    explicit = domain.get('values')
                    if domain.get('bits') is not None:
                        bits = domain['bits']
                        if (
                            base not in ('float', 'half', 'min16float')
                            or not bits
                            or any(type(b) is not int or not 0 <= b <= 0xFFFFFFFF for b in bits)
                        ):
                            raise ValueError('Raw input bits require a nonempty uint32 list for a float parameter')
                        part.append(bits[(row + r + col) % len(bits)])
                        continue
                    value = (
                        explicit[(row + r + col) % len(explicit)]
                        if explicit
                        else low
                        if row == 0
                        else high
                        if row == 1
                        else (
                            rng.randint(int(low), int(high))
                            if base in ('int', 'uint', 'bool')
                            else rng.uniform(low, high)
                        )
                    )
                    if base in ('int', 'uint', 'bool'):
                        part.append(int(bool(value)) if base == 'bool' else int(value) & 0xFFFFFFFF)
                    else:
                        part.append(struct.unpack('<I', struct.pack('<f', value))[0])
                values.extend(part + [0] * (4 - width))
        if not params:
            values.extend([0] * 4)
    payload = struct.pack('<' + 'I' * len(values), *values)
    project = {
        'schemaVersion': 2,
        'name': 'Numeric function: ' + name,
        'backend': 'vulkan',
        'source': {'file': 'original.hlsl', 'entry': 'CysfMain', 'profile': 'cs_6_0', 'options': ['-O3']},
        'resources': [
            {
                'name': 'CysfInput',
                'type': 'structured_buffer',
                'kind': 'srv',
                'register': 0,
                'space': 1,
                'dtype': 'uint32',
                'components': 4,
                'count': rows * input_slots,
            },
            *[
                {
                    'name': n,
                    'type': 'structured_buffer',
                    'kind': 'uav',
                    'register': i,
                    'space': 1,
                    'dtype': dt,
                    'components': 4,
                    'count': rows * len(result_slots),
                }
                for i, (n, dt) in enumerate([('CysfValues', 'float32'), ('CysfBits', 'uint32')])
            ],
        ],
        'tests': [
            {
                'id': 'numeric-domain',
                'count': rows,
                'constants': [rows, 0, 0, 0],
                'buffers': {
                    'CysfInput': {'file': 'inputs.bin'},
                    'CysfValues': {'generator': 'fill', 'value': 0},
                    'CysfBits': {'generator': 'fill', 'value': 0},
                },
            }
        ],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {
            'allow_precision_change': False,
            'allow_approximation': False,
            'allow_thread_group_change': False,
            'preserved_precision_uses': _precision_uses(_hlsl_code_only(wrapper)),
            'preserved_intrinsic_calls': _approximate_calls(_hlsl_code_only(wrapper)),
        },
        'benchmark': {
            'cases': ['numeric-domain'],
            'warmup': 32,
            'repetitions': 31,
            'rounds': 3,
            'max_cv': 0.1,
            'min_gain': 0.03,
        },
    }
    if len(wrapper.encode()) + len(payload) > 2 * 1024**2:
        raise ValueError('Function fixture exceeds 2 MiB')
    target.mkdir(parents=True)
    (target / 'original.hlsl').write_text(wrapper, encoding='utf-8')
    (target / 'inputs.bin').write_bytes(payload)
    write_json(target / 'project.cysf.json', project)
    try:
        load_project(target / 'project.cysf.json')
    except Exception:
        # Preserve diagnostics rather than remove user-visible trial inputs.
        raise
    receipt = {
        'source': str(file),
        'source_sha256': analysis['source_sha256'],
        'function_id': function_id,
        'name': name,
        'rows': rows,
        'seed': seed,
        'domains': domains,
        'parameters': params,
        'recorded_result_vectors': len(result_slots),
        'scope': 'Batched numeric compute fixture, including return/out/inout values, finite numeric and exact bit comparisons. No texture or derivative emulation.',
        'project': str(target / 'project.cysf.json'),
        'validated': False,
        'benchmarked': False,
    }
    write_json(target / 'function-fixture.json', receipt)
    return receipt
