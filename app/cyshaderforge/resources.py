"""Portable resource layouts, independent of DirectX/Vulkan objects."""

from __future__ import annotations
import math
import struct

SCALARS = {
    'uint8': 'B',
    'int8': 'b',
    'uint16': 'H',
    'int16': 'h',
    'uint32': 'I',
    'int32': 'i',
    'uint64': 'Q',
    'int64': 'q',
    'float16': 'e',
    'float32': 'f',
    'float64': 'd',
}
FORMATS = {}
for prefix, channels in [('r', 1), ('rg', 2), ('rgba', 4)]:
    for suffix, dtype in [
        ('32_float', 'float32'),
        ('32_uint', 'uint32'),
        ('32_sint', 'int32'),
        ('16_float', 'float16'),
        ('16_uint', 'uint16'),
        ('16_sint', 'int16'),
        ('8_uint', 'uint8'),
        ('8_sint', 'int8'),
        ('8_unorm', 'uint8'),
        ('8_snorm', 'int8'),
    ]:
        FORMATS[prefix + suffix] = {
            'dtype': dtype,
            'components': channels,
            'bytes': channels * struct.calcsize(SCALARS[dtype]),
        }


def category(resource):
    return resource.get('type', 'structured_buffer')


def scalar_size(dtype):
    return struct.calcsize('<' + SCALARS[dtype])


def stride(resource):
    if category(resource) == 'texture':
        return FORMATS[resource['format']]['bytes']
    if category(resource) == 'constant_buffer':
        return resource['byte_size']
    if resource.get('dtype') == 'struct':
        return resource['stride']
    return scalar_size(resource.get('dtype', 'uint32')) * resource.get('components', 1)


def subresources(resource):
    """Tight layer-major, mip-major bytes; x fastest, then y, then z."""
    w, h, d = resource['extent']
    layers = resource.get('layers', 1)
    mips = resource.get('mip_levels', 1)
    offset = 0
    result = []
    for layer in range(layers):
        for mip in range(mips):
            extent = [max(1, w >> mip), max(1, h >> mip), max(1, d >> mip)]
            size = math.prod(extent) * stride(resource)
            result.append({'layer': layer, 'mip': mip, 'extent': extent, 'offset': offset, 'byte_size': size})
            offset += size
    return result


def element_count(resource, case):
    if category(resource) == 'texture':
        return sum(math.prod(s['extent']) for s in subresources(resource))
    if category(resource) == 'constant_buffer':
        return 1
    return resource.get('count', case['count'])


def byte_size(resource, case):
    if category(resource) == 'sampler':
        return 0
    return element_count(resource, case) * stride(resource)


def fields(resource):
    if resource.get('dtype') == 'struct':
        return resource['fields']
    dtype = resource.get('dtype', 'uint32')
    components = resource.get('components', 1)
    if category(resource) == 'texture':
        dtype = FORMATS[resource['format']]['dtype']
        components = FORMATS[resource['format']]['components']
    return [{'name': 'value', 'dtype': dtype, 'components': components, 'offset': 0}]


def validate_resource(resource):
    kind = resource['kind']
    type = category(resource)
    common = {'name', 'type', 'kind', 'register', 'space', 'descriptor_array'}
    extras = {
        'sampler': {'filter', 'address', 'min_lod', 'max_lod'},
        'texture': {'format', 'dimension', 'extent', 'layers', 'mip_levels'},
        'constant_buffer': {'byte_size'},
        'acceleration_structure': {'dtype', 'components', 'count', 'instances', 'geometry', 'opaque', 'indices'},
    }
    allowed = common | extras.get(type, {'dtype', 'components', 'count', 'stride', 'fields'})
    if set(resource) - allowed:
        raise ValueError(f'Fields do not apply to resource type {type}: {sorted(set(resource) - allowed)}')
    if 'descriptor_array' in resource and type in ('vertex_buffer', 'index_buffer'):
        raise ValueError('IA buffers cannot be descriptor arrays')
    if type == 'acceleration_structure':
        divisor = 2 if resource.get('geometry', 'triangles') == 'aabbs' else 3
        if (
            kind != 'srv'
            or resource.get('dtype') != 'float32'
            or resource.get('components') != 3
            or ('indices' not in resource and resource['count'] % divisor)
        ):
            raise ValueError(
                'Acceleration structures require SRV packed float3 records: triples for triangles, min/max pairs for AABBs'
            )
        if 'descriptor_array' in resource:
            raise ValueError('Acceleration structure descriptor arrays are not implemented')
        for instance in resource['instances']:
            # Validate the float32 transform actually sent to the APIs, including invertibility.
            t = struct.unpack('<12f', struct.pack('<12f', *instance['transform']))
            det = (
                t[0] * (t[5] * t[10] - t[6] * t[9])
                - t[1] * (t[4] * t[10] - t[6] * t[8])
                + t[2] * (t[4] * t[9] - t[5] * t[8])
            )
            if not all(math.isfinite(v) for v in t) or not math.isfinite(det) or det == 0:
                raise ValueError('Ray instance transform must be finite and invertible in float32')
        return
    if type == 'index_buffer':
        if kind != 'index' or resource.get('dtype') not in ('uint16', 'uint32') or resource.get('components', 1) != 1:
            raise ValueError('Index buffers require uint16/uint32 scalars and kind index')
        return
    if type == 'vertex_buffer':
        if kind != 'vertex' or resource['register'] > 15:
            raise ValueError('Vertex buffers require kind vertex and slot 0..15')
        kind = 'srv'
    if type == 'sampler':
        if kind != 'sampler':
            raise ValueError('Sampler resource requires kind sampler')
        if resource.get('min_lod', 0) > resource.get('max_lod', 16):
            raise ValueError('Sampler min_lod exceeds max_lod')
        return
    if type == 'constant_buffer':
        if kind != 'cbv' or resource['byte_size'] % 16:
            raise ValueError('Constant buffers require kind cbv and a 16-byte size multiple')
        return
    if kind not in ('srv', 'uav'):
        raise ValueError('Data resources require kind srv/uav')
    if type == 'texture':
        dim = resource['dimension']
        w, h, d = resource['extent']
        layers = resource.get('layers', 1)
        if dim == '1d' and (h != 1 or d != 1):
            raise ValueError('1D textures require height/depth 1')
        if dim in ('2d', 'cube') and d != 1:
            raise ValueError('2D/cube textures require depth 1')
        if dim == '3d' and layers != 1:
            raise ValueError('3D texture arrays are unsupported')
        if dim == 'cube' and (w != h or layers % 6 or kind == 'uav'):
            raise ValueError('Cube SRVs require square faces and layers multiple of 6')
        if resource.get('mip_levels', 1) > max(w, h, d).bit_length():
            raise ValueError('Too many mip levels')
        if kind == 'uav' and resource.get('mip_levels', 1) != 1:
            raise ValueError('Writable texture views require one mip')
        return
    if type == 'byte_address_buffer' and (
        resource.get('dtype', 'uint32') != 'uint32' or resource.get('components', 1) != 1
    ):
        raise ValueError('Byte-address fixtures use uint32 words')
    if type == 'typed_buffer':
        if resource.get('dtype') == 'struct' or resource.get('components', 1) not in (1, 2, 4):
            raise ValueError('Typed buffers require scalar/2/4 component format')
        if resource.get('dtype', 'uint32') not in ('float32', 'int32', 'uint32'):
            raise ValueError('Typed buffers currently require 32-bit components')
    if resource.get('dtype') == 'struct':
        occupied = set()
        names = set()
        for field in resource['fields']:
            if field['name'] in names:
                raise ValueError('Duplicate structured field name')
            names.add(field['name'])
            size = scalar_size(field['dtype']) * field.get('components', 1)
            offset = field['offset']
            if offset % scalar_size(field['dtype']) or offset + size > resource['stride']:
                raise ValueError('Field alignment/extent exceeds structured stride')
            span = set(range(offset, offset + size))
            if span & occupied:
                raise ValueError('Overlapping structured fields')
            occupied |= span
    elif resource.get('fields') or resource.get('stride'):
        raise ValueError('fields/stride require dtype struct')
    if stride(resource) % 4:
        raise ValueError('GPU buffer stride must be a multiple of four bytes')


def pack_values(resource, count, values):
    layout = fields(resource)
    record_size = stride(resource)
    if resource.get('dtype') == 'struct':
        if len(values) != count:
            raise ValueError('Structured fixture record count differs')
        output = bytearray(count * record_size)
        for i, record in enumerate(values):
            if set(record) != {f['name'] for f in layout}:
                raise ValueError('Structured fixture fields differ from layout')
            for field in layout:
                n = field.get('components', 1)
                value = record[field['name']]
                if n == 1:
                    value = [value]
                if len(value) != n:
                    raise ValueError('Structured fixture vector length differs')
                struct.pack_into('<' + SCALARS[field['dtype']] * n, output, i * record_size + field['offset'], *value)
        return bytes(output)
    field = layout[0]
    components = field.get('components', 1)
    if values and isinstance(values[0], (list, tuple)):
        values = [v for record in values for v in record]
    if len(values) != count * components:
        raise ValueError('Fixture component count differs from resource dimensions')
    return struct.pack('<' + SCALARS[field['dtype']] * len(values), *values)


def fixture_bytes(resource, case, fixture):
    count = element_count(resource, case)
    if category(resource) == 'constant_buffer':
        values = fixture.get('values', [fixture.get('value', 0)] * (resource['byte_size'] // 4))
        if len(values) * 4 != resource['byte_size']:
            raise ValueError('Constant buffer values must be uint32 words covering byte_size')
        return struct.pack('<' + 'I' * len(values), *values)
    if 'values' in fixture:
        return pack_values(resource, count, fixture['values'])
    if fixture['generator'] == 'fill':
        value = fixture.get('value', 0)
        if resource.get('dtype') == 'struct':
            return pack_values(resource, count, [value] * count)
        return pack_values(
            resource,
            count,
            [value] * count
            if isinstance(value, (list, tuple))
            else [value] * count * fields(resource)[0].get('components', 1),
        )
    import random

    rng = random.Random(fixture.get('seed', 0))

    def generate(field):
        dtype = field['dtype']
        size = scalar_size(dtype) * 8
        value = lambda: (
            rng.uniform(-100, 100)
            if dtype.startswith('float')
            else rng.getrandbits(size)
            if dtype.startswith('uint')
            else rng.randint(-min(10000, 1 << (size - 1)), min(10000, (1 << (size - 1)) - 1))
        )
        return value() if field.get('components', 1) == 1 else [value() for _ in range(field['components'])]

    layout = fields(resource)
    values = [
        {f['name']: generate(f) for f in layout} if resource.get('dtype') == 'struct' else generate(layout[0])
        for _ in range(count)
    ]
    return pack_values(resource, count, values)


def binding(resource):
    return resource['register'] + {'srv': 0, 'uav': 32, 'cbv': 64, 'sampler': 96}[resource['kind']]


def validate_bindings(resources):
    """A bounded HLSL descriptor array has one fixture per fully populated element."""
    names = set()
    occupied = set()
    arrays = {}
    for r in resources:
        if r['name'] in names:
            raise ValueError('Duplicate resource name')
        names.add(r['name'])
        a = r.get('descriptor_array', {})
        index = a.get('index', 0)
        size = a.get('size', 1)
        if index >= size or r['register'] + size > 32:
            raise ValueError('Descriptor array index/register range out of bounds')
        slot = (r['kind'], r.get('space', 0), r['register'] + index)
        if slot in occupied:
            raise ValueError('Duplicate resource register/array element')
        occupied.add(slot)
        if a:
            arrays.setdefault((r['kind'], r.get('space', 0), r['register']), []).append(r)
    for key, members in arrays.items():
        size = members[0]['descriptor_array']['size']
        if len(members) != size or {r['descriptor_array']['index'] for r in members} != set(range(size)):
            raise ValueError('Descriptor arrays require every element exactly once')

        # Resource lengths and texture extents may differ, their shader ABI may not.
        def signature(r):
            return (
                category(r),
                r.get('dtype'),
                r.get('components', 1),
                r.get('stride'),
                r.get('fields'),
                r.get('byte_size'),
                r.get('format'),
                r.get('dimension'),
                r.get('layers', 1) > (6 if r.get('dimension') == 'cube' else 1),
            )

        if any(r['descriptor_array']['size'] != size or signature(r) != signature(members[0]) for r in members):
            raise ValueError('Descriptor array elements require identical shader layouts and size declarations')
