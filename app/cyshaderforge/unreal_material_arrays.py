"""Controlled Texture2DArray resources, integer layer selection and CPU oracle."""

import copy
import json
import math
import struct
from pathlib import Path
from jsonschema import Draft202012Validator, ValidationError
from .project import confined

ASSET = '/Game/CysfDemo/M_ArrayTextured'
SHADER = 'FCysfMaterialArrayPS'
WORKLOAD = 'controlled_material_array_v1'
ORACLE = 'point_array_emissive_v1'
DEFAULT = {
    'schemaVersion': 1,
    'oracle': ORACLE,
    'cases': [
        {'id': 'base', 'texture': 'a', 'layer': 0, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1},
        {'id': 'middle', 'texture': 'a', 'layer': 1, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1},
        {'id': 'last', 'texture': 'a', 'layer': 2, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1},
        {'id': 'wrap', 'texture': 'a', 'layer': 2, 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 0.5},
        {'id': 'swap', 'texture': 'b', 'layer': 1, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1},
        {'id': 'clamp', 'texture': 'b', 'layer': 0, 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 2},
        {'id': 'zero', 'texture': 'b', 'layer': 1, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 0},
        {'id': 'negative', 'texture': 'a', 'layer': 1, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': -1},
    ],
}


def validate(suite):
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-array-inputs-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(suite)
    except ValidationError as exc:
        raise ValueError('Invalid array Material inputs: ' + exc.message) from exc
    if len({c['id'] for c in suite['cases']}) != len(suite['cases']):
        raise ValueError('Array input IDs must be unique')
    for c in suite['cases']:
        if any(not math.isfinite(v) for v in (*c['uv_scale'], *c['uv_offset'], c['gain'])):
            raise ValueError('Array inputs must be finite')
        if c['layer'] > (2 if c['texture'] == 'a' else 1):
            raise ValueError('Layer exceeds the selected texture array')
    return copy.deepcopy(suite)


def resources(root, state):
    from .unreal_material_dependencies import verify

    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-array-context-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(state)
    except ValidationError as exc:
        raise ValueError('Invalid array Material resource context: ' + exc.message) from exc
    verify(root, state)
    validate(state['input_suite'])
    if {r['key'] for r in state['dependencies']} != {'a', 'b'}:
        raise ValueError('Array Material requires both distinct arrays')
    result = {}
    for row in state['dependencies']:
        key = row['key']
        width, height, layers = (4, 4, 3) if key == 'a' else (3, 2, 2)
        if (row['width'], row['height'], row['layers']) != (width, height, layers) or row[
            'asset_path'
        ] != '/Game/CysfDemo/T_CysfArray' + key.upper():
            raise ValueError('Unsupported array texture identity or dimensions')
        layout = [{'layer': i, 'offset': i * width * height * 8} for i in range(layers)]
        if row['layer_layout'] != layout:
            raise ValueError('Layer offsets differ from the packed array')
        data = confined(Path(root).resolve(), row['texels_file']).read_bytes()
        if len(data) != width * height * layers * 8:
            raise ValueError('Array texel byte length differs')
        pixels = struct.unpack('<' + 'e' * (len(data) // 2), data)
        if any(not math.isfinite(v) or abs(v) > 16 for v in pixels):
            raise ValueError('Array texels must be finite within [-16,16]')
        result[key] = {**row, 'pixels': pixels}
    return result


def expected(resource, case, x, y, width, height):
    from .unreal_material_texture import expected as point_expected

    size = resource['width'] * resource['height'] * 4
    offset = int(case['layer']) * size
    return point_expected(
        {**resource, 'kind': 'texture2d', 'pixels': resource['pixels'][offset : offset + size]},
        case,
        x,
        y,
        width,
        height,
    )
