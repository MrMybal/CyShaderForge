"""Controlled fractional-LOD/trilinear profile with an independent CPU oracle."""

import copy
import json
import math
from pathlib import Path
from jsonschema import Draft202012Validator, ValidationError
from .unreal_material_texture import f32
from .unreal_material_inputs import truncate_half
from .unreal_material_mips import packed_resources, bilinear

ASSET = '/Game/CysfDemo/M_Trilinear'
SHADER = 'FCysfMaterialTrilinearPS'
WORKLOAD = 'controlled_material_trilinear_v1'
ORACLE = 'trilinear_emissive_coarse_grid4_v1'
DEFAULT = {
    'schemaVersion': 1,
    'oracle': ORACLE,
    'cases': [
        {'id': 'base', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 0},
        {'id': 'quarter', 'texture': 'a', 'uv_scale': [2, 2], 'uv_offset': [-0.25, 0.25], 'gain': 0.5, 'lod': 0.25},
        {'id': 'half', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 0.5},
        {'id': 'near_next', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 0.9375},
        {'id': 'upper', 'texture': 'a', 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 1, 'lod': 1.5},
        {'id': 'last', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1, 'lod': 3},
        {'id': 'clamp', 'texture': 'b', 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 2, 'lod': 1.25},
        {'id': 'zero', 'texture': 'b', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 0, 'lod': 0.5},
    ],
}


def validate(suite):
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-trilinear-inputs-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(suite)
    except ValidationError as exc:
        raise ValueError('Invalid trilinear Material inputs: ' + exc.message) from exc
    if len({c['id'] for c in suite['cases']}) != len(suite['cases']):
        raise ValueError('Trilinear input IDs must be unique')
    for c in suite['cases']:
        if any(not math.isfinite(v) for v in (*c['uv_scale'], *c['uv_offset'], c['gain'], c['lod'])):
            raise ValueError('Trilinear inputs must be finite')
        if c['lod'] > (3 if c['texture'] == 'a' else 2):
            raise ValueError('LOD exceeds the selected texture mip chain')
    return copy.deepcopy(suite)


def resources(root, state):
    return packed_resources(root, state, 'unreal-material-trilinear-context-v1.schema.json', validate, 'T_CysfTri')


def expected(resource, case, x, y, width, height):
    low = math.floor(case['lod'])
    high = min(low + 1, resource['mips'] - 1)
    fraction = f32(case['lod'] - low)
    coarse = resource['mip_layout'][high]
    uv = []
    for pos, extent, scale, offset, size in zip(
        (x, y), (width, height), case['uv_scale'], case['uv_offset'], (coarse['width'], coarse['height'])
    ):
        coordinate = f32(f32(f32((pos + 0.5) * f32(1 / extent)) * scale) + offset)
        uv.append(f32(math.floor(f32(f32(coordinate * (size * 4)) + 0.5)) / (size * 4)))

    def sample(lod):
        mip = resource['mip_layout'][lod]
        return bilinear(resource, lod, [f32(f32(u * s) - 0.5) for u, s in zip(uv, (mip['width'], mip['height']))])

    a, b = sample(low), sample(high)
    return tuple(
        truncate_half(max(0, f32(f32(f32(av * (1 - fraction)) + f32(bv * fraction)) * case['gain'])))
        for av, bv in zip(a, b)
    ) + (1.0,)
