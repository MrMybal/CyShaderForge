"""Independent point-sampling oracle and bounded texture resource contract."""

import copy
import base64
import json
import math
from pathlib import Path
import struct
from jsonschema import Draft202012Validator, ValidationError
from .project import confined
from .unreal_material_inputs import truncate_half

ASSET = '/Game/CysfDemo/M_Textured'
SHADER = 'FCysfMaterialTexturePS'
WORKLOAD = 'controlled_material_texture_v1'
ASSETS = (ASSET, '/Game/CysfDemo/M_MipTextured', '/Game/CysfDemo/M_Trilinear', '/Game/CysfDemo/M_ArrayTextured')
SHADERS = (SHADER, 'FCysfMaterialMipPS', 'FCysfMaterialTrilinearPS', 'FCysfMaterialArrayPS')
WORKLOADS = (
    WORKLOAD,
    'controlled_material_mips_v1',
    'controlled_material_trilinear_v1',
    'controlled_material_array_v1',
)
DEFAULT = {
    'schemaVersion': 1,
    'oracle': 'point_texture_emissive_v1',
    'cases': [
        {'id': 'base', 'texture': 'a', 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1},
        {'id': 'wrap', 'texture': 'a', 'uv_scale': [2, 2], 'uv_offset': [-0.25, 0.25], 'gain': 0.5},
        {'id': 'clamp', 'texture': 'b', 'uv_scale': [2, -1], 'uv_offset': [-0.25, 1.25], 'gain': 2},
        {'id': 'zero', 'texture': 'b', 'uv_scale': [0, 0], 'uv_offset': [0.375, 0.625], 'gain': 0},
    ],
}


def validate(suite):
    if isinstance(suite, dict) and suite.get("oracle") == "point_array_emissive_v1":
        from .unreal_material_arrays import validate as array_validate

        return array_validate(suite)
    if isinstance(suite, dict) and suite.get("oracle") == "trilinear_emissive_coarse_grid4_v1":
        from .unreal_material_trilinear import validate as tri_validate

        return tri_validate(suite)
    if isinstance(suite, dict) and suite.get("oracle") == "bilinear_mip_emissive_grid16_v1":
        from .unreal_material_mips import validate as mip_validate

        return mip_validate(suite)
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-texture-inputs-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(suite)
    except ValidationError as exc:
        raise ValueError('Invalid texture Material input suite: ' + exc.message) from exc
    if len({c['id'] for c in suite['cases']}) != len(suite['cases']):
        raise ValueError('Texture input IDs must be unique')
    if any(not math.isfinite(v) for c in suite['cases'] for v in (*c['uv_scale'], *c['uv_offset'], c['gain'])):
        raise ValueError('Texture inputs must be finite')
    return copy.deepcopy(suite)


def resources(root, state):
    if state.get("asset_path") == ASSETS[3]:
        from .unreal_material_arrays import resources as array_resources

        return array_resources(root, state)
    if state.get("asset_path") == ASSETS[2]:
        from .unreal_material_trilinear import resources as tri_resources

        return tri_resources(root, state)
    if state.get("asset_path") == ASSETS[1]:
        from .unreal_material_mips import resources as mip_resources

        return mip_resources(root, state)
    from .unreal_material_dependencies import verify

    schema = json.loads((Path(__file__).parent / 'schemas/unreal-material-texture-context-v1.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(state)
    except ValidationError as exc:
        raise ValueError('Invalid texture Material resource context: ' + exc.message) from exc
    verify(root, state)
    validate(state.get('input_suite'))
    if state['input_suite']['oracle'] != 'point_texture_emissive_v1':
        raise ValueError('Point Material input profile differs')
    rows = state.get('dependencies', [])
    if len(rows) != 2 or {r.get('key') for r in rows} != {'a', 'b'}:
        raise ValueError('Texture Material requires exactly both declared textures')
    result = {}
    for row in rows:
        key = row['key']
        width = row.get('width')
        height = row.get('height')
        if (
            type(width) != int
            or type(height) != int
            or not 1 <= width <= 16
            or not 1 <= height <= 16
            or row.get('kind') != 'texture2d'
            or row.get('asset_path') != ('/Game/CysfDemo/T_CysfA' if key == 'a' else '/Game/CysfDemo/T_CysfB')
            or row.get('filter') != 'nearest'
            or row.get('address') not in ('wrap', 'clamp')
            or row.get('format') != 'rgba16f_le'
            or row.get('mips') != 1
            or row.get('srgb') is not False
        ):
            raise ValueError('Unsupported texture resource contract')
        data = confined(Path(root).resolve(), row['texels_file']).read_bytes()
        if len(data) != width * height * 8:
            raise ValueError('Texture texel length differs from declared dimensions')
        values = struct.unpack('<' + 'e' * (width * height * 4), data)
        if any(not math.isfinite(v) or abs(v) > 16 for v in values):
            raise ValueError('Texture texels must be finite and within [-16,16]')
        result[key] = {**row, 'pixels': values}
    return result


def f32(v):
    return struct.unpack('<f', struct.pack('<f', v))[0]


def encoded_resources(root, state):
    resources(root, state)
    return [
        {
            **row,
            'texels_base64': base64.b64encode(confined(Path(root).resolve(), row['texels_file']).read_bytes()).decode(
                'ascii'
            ),
        }
        for row in state['dependencies']
    ]


def expected(resource, case, x, y, width, height):
    if resource.get("kind") == "texture2darray":
        from .unreal_material_arrays import expected as array_expected

        return array_expected(resource, case, x, y, width, height)
    if resource.get("filter") == "trilinear":
        from .unreal_material_trilinear import expected as tri_expected

        return tri_expected(resource, case, x, y, width, height)
    if resource.get("filter") == "bilinear":
        from .unreal_material_mips import expected as mip_expected

        return mip_expected(resource, case, x, y, width, height)
    coordinates = []
    for pos, extent, scale, offset, size in zip(
        (x, y), (width, height), case['uv_scale'], case['uv_offset'], (resource['width'], resource['height'])
    ):
        uv = f32(f32(f32((pos + 0.5) * f32(1 / extent)) * scale) + offset)
        if resource['address'] == 'wrap':
            uv = f32(uv - math.floor(uv))
        coordinates.append(min(size - 1, max(0, math.floor(f32(uv * size)))))
    index = (coordinates[1] * resource['width'] + coordinates[0]) * 4
    return tuple(truncate_half(max(0, f32(v * case['gain']))) for v in resource['pixels'][index : index + 3]) + (1.0,)
