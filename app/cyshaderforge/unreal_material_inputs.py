"""Versioned, bounded inputs and independent oracle for the controlled Material graph."""

import copy
import json
import math
from pathlib import Path
import struct
from jsonschema import Draft202012Validator, ValidationError

ASSET = '/Game/CysfDemo/M_Parameterized'
WORKLOAD = 'controlled_material_parameters_v1'
QUANTIZATION = 'd3d_float32_to_float16_rtz'
DEFAULT = {
    'schemaVersion': 1,
    'oracle': 'linear_emissive_v1',
    'cases': [
        {'id': 'default', 'color': [0.25, 0.5, 0.75], 'gain': 1, 'bias': [0, 0, 0]},
        {'id': 'zero', 'color': [0, 0, 0], 'gain': 0, 'bias': [0, 0, 0]},
        {'id': 'negative', 'color': [-0.5, 0.25, -1], 'gain': 0.5, 'bias': [0.125, -0.25, 0.5]},
        {'id': 'hdr', 'color': [2, 4, 8], 'gain': 2, 'bias': [-0.5, 0.25, 1]},
        {'id': 'mixed', 'color': [1, 0.125, 0.5], 'gain': -0.5, 'bias': [0.75, 0.25, -0.125]},
    ],
}


def validate(suite):
    schema = json.loads(
        (Path(__file__).parent / 'schemas/unreal-material-inputs-v1.schema.json').read_text(encoding='utf8')
    )
    try:
        Draft202012Validator(schema).validate(suite)
    except ValidationError as exc:
        raise ValueError('Invalid controlled material input suite: ' + exc.message) from exc
    ids = [c['id'] for c in suite['cases']]
    if len(ids) != len(set(ids)):
        raise ValueError('Material input IDs must be unique')
    if any(not math.isfinite(v) for c in suite['cases'] for v in (*c['color'], c['gain'], *c['bias'])):
        raise ValueError('Material inputs must be finite')
    return copy.deepcopy(suite)


def raw_expected(parameters):
    return tuple(
        max(0.0, color * parameters['gain'] + bias) for color, bias in zip(parameters['color'], parameters['bias'])
    ) + (1.0,)


def truncate_half(value):
    encoded = struct.unpack('<H', struct.pack('<e', value))[0]
    nearest = struct.unpack('<e', struct.pack('<H', encoded))[0]
    if nearest > value:
        encoded -= 1
    return struct.unpack('<e', struct.pack('<H', encoded))[0]


def expected(parameters):
    # Bounded multiples of 1/16 have exact float32 products and sums. Quantize the
    # oracle to the RGBA16F render target before comparing its float32 readback.
    # Direct3D render target conversion uses round-to-zero, unlike Python's half pack.
    return tuple(truncate_half(value) for value in raw_expected(parameters))
