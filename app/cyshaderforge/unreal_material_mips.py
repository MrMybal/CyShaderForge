"""Versioned bilinear/integer-LOD fixture, independent of the point profile."""

import copy
import json
import math
import struct
from pathlib import Path
from jsonschema import Draft202012Validator, ValidationError
from .project import confined
from .unreal_material_texture import f32
from .unreal_material_inputs import truncate_half

ASSET = '/Game/CysfDemo/M_MipTextured'
SHADER = 'FCysfMaterialMipPS'
WORKLOAD = 'controlled_material_mips_v1'
ORACLE = 'bilinear_mip_emissive_grid16_v1'
DEFAULT = {
    'schemaVersion': 1,
    'oracle': ORACLE,
    'cases': [
        {'id': 'base', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 0},
        {'id': 'mip1', 'texture': 'a', 'uv_scale': [2, 2], 'uv_offset': [-0.25, 0.25], 'gain': 0.5, 'lod': 1},
        {'id': 'last', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 3},
        {'id': 'clamp', 'texture': 'b', 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 2, 'lod': 1},
        {'id': 'border', 'texture': 'b', 'uv_scale': [0, 0], 'uv_offset': [0, 1], 'gain': 1, 'lod': 0},
        {'id': 'zero', 'texture': 'b', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 0, 'lod': 2},
    ],
}


def validate(suite):
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-mip-inputs-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(suite)
    except ValidationError as exc:
        raise ValueError('Invalid mip Material inputs: ' + exc.message) from exc
    if len({c['id'] for c in suite['cases']}) != len(suite['cases']):
        raise ValueError('Mip input IDs must be unique')
    for c in suite['cases']:
        if any(not math.isfinite(v) for v in (*c['uv_scale'], *c['uv_offset'], c['gain'])):
            raise ValueError('Mip inputs must be finite')
        if c['lod'] > (3 if c['texture'] == 'a' else 2):
            raise ValueError('LOD exceeds the selected texture mip chain')
    return copy.deepcopy(suite)


def resources(root, state):
    return packed_resources(root, state, 'unreal-material-mip-context-v1.schema.json', validate, 'T_CysfMip')


def packed_resources(root, state, schema_name, validate_inputs, texture_prefix):
    from .unreal_material_dependencies import verify

    schema = json.loads((Path(__file__).parent / 'schemas' / schema_name).read_text())
    try:
        Draft202012Validator(schema).validate(state)
    except ValidationError as exc:
        raise ValueError('Invalid mip Material resource context: ' + exc.message) from exc
    verify(root, state)
    validate_inputs(state['input_suite'])
    if {r['key'] for r in state['dependencies']} != {'a', 'b'}:
        raise ValueError('Mip Material requires both distinct textures')
    result = {}
    for row in state['dependencies']:
        key = row['key']
        size = 8 if key == 'a' else 4
        count = 4 if key == 'a' else 3
        if (
            row['width'] != size
            or row['height'] != size
            or row['mips'] != count
            or row['asset_path'] != '/Game/CysfDemo/' + texture_prefix + key.upper()
        ):
            raise ValueError('Unsupported mip texture identity or dimensions')
        chain = [
            {
                'width': max(1, size >> m),
                'height': max(1, size >> m),
                'offset': sum(max(1, size >> i) ** 2 * 8 for i in range(m)),
            }
            for m in range(count)
        ]
        if row['mip_layout'] != chain:
            raise ValueError('Mip offsets or dimensions differ from the packed chain')
        data = confined(Path(root).resolve(), row['texels_file']).read_bytes()
        if len(data) != sum(m['width'] * m['height'] * 8 for m in chain):
            raise ValueError('Mip texel byte length differs')
        pixels = struct.unpack('<' + 'e' * (len(data) // 2), data)
        if any(not math.isfinite(v) or abs(v) > 16 for v in pixels):
            raise ValueError('Mip texels must be finite within [-16,16]')
        result[key] = {**row, 'pixels': pixels}
    return result


def expected(resource, case, x, y, width, height):
    lod = int(case['lod'])
    mip = resource['mip_layout'][lod]
    sx, sy = mip['width'], mip['height']
    coords = []
    for pos, extent, scale, offset, size in zip((x, y), (width, height), case['uv_scale'], case['uv_offset'], (sx, sy)):
        uv = f32(f32(f32((pos + 0.5) * f32(1 / extent)) * scale) + offset)
        # The fixture shader explicitly snaps UV to 1/16 texel before sampling.
        uv = f32(math.floor(f32(f32(uv * (size * 16)) + 0.5)) / (size * 16))
        coords.append(f32(f32(uv * size) - 0.5))
    values = bilinear(resource, lod, coords)
    return tuple(truncate_half(max(0, f32(v * case['gain']))) for v in values) + (1.0,)


def bilinear(resource, lod, coords):
    """Raw float32 interpolation; output conversion occurs after all mip blending."""
    mip = resource['mip_layout'][lod]
    sx, sy = mip['width'], mip['height']
    ix, iy = map(math.floor, coords)
    fx, fy = (f32(coords[0] - ix), f32(coords[1] - iy))

    def sample(x, y, c):
        x = x % sx if resource['address'] == 'wrap' else min(sx - 1, max(0, x))
        y = y % sy if resource['address'] == 'wrap' else min(sy - 1, max(0, y))
        return resource['pixels'][mip['offset'] // 2 + (y * sx + x) * 4 + c]

    result = []
    for c in range(3):
        a = f32(f32(sample(ix, iy, c) * (1 - fx)) + f32(sample(ix + 1, iy, c) * fx))
        b = f32(f32(sample(ix, iy + 1, c) * (1 - fx)) + f32(sample(ix + 1, iy + 1, c) * fx))
        value = f32(f32(a * (1 - fy)) + f32(b * fy))
        result.append(value)
    return tuple(result)
