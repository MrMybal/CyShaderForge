"""Bounded literal R32_UINT mip chains and exact compute output oracle."""

import json
from pathlib import Path
from jsonschema import Draft202012Validator
from .unreal_compute_plan import MAX_BYTES, MAX_ELEMENTS, SENTINEL


def schema():
    return json.loads(
        (Path(__file__).parent / 'schemas/unreal-texture-compute-plan-v1.schema.json').read_text(encoding='utf8')
    )


def extent(case, level=None):
    level = case['mip_level'] if level is None else level
    return max(1, case['width'] >> level), max(1, case['height'] >> level)


def validate(value):
    errors = list(Draft202012Validator(schema()).iter_errors(value))
    if errors:
        raise ValueError('Invalid texture compute plan: ' + errors[0].message)
    if type(value['schemaVersion']) != int:
        raise ValueError('Texture schema version must be an integer')
    if len({r['id'].lower() for r in value['cases']}) != len(value['cases']):
        raise ValueError('Duplicate texture case id')
    total = 0
    for row in value['cases']:
        if any(type(row[k]) != int for k in ('width', 'height', 'mip_level', 'multiplier', 'addend', 'xor_mask')):
            raise ValueError('Texture extents and parameters must be integers')
        levels = max(row['width'], row['height']).bit_length()
        if len(row['mips']) != levels or row['mip_level'] >= levels:
            raise ValueError('Expected a complete texture mip chain and an existing selected mip')
        for level, texels in enumerate(row['mips']):
            w, h = extent(row, level)
            if len(texels) != w * h:
                raise ValueError('Texture mip size differs from its extent')
            if any(type(v) != int for v in texels):
                raise ValueError('Texture texels must be uint32 integers')
            total += len(texels)
    if total > MAX_ELEMENTS:
        raise ValueError('Texture plan texel budget exceeded')
    if len(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False).encode('utf8')) > MAX_BYTES:
        raise ValueError('Texture plan exceeds 4 MiB when serialized')
    return value


def load(file):
    file = Path(file)
    if file.stat().st_size > MAX_BYTES:
        raise ValueError('Texture plan exceeds 4 MiB')
    return validate(json.loads(file.read_text(encoding='utf-8-sig')))


def expected(case):
    return [
        ((v * case['multiplier'] + case['addend']) & 0xFFFFFFFF) ^ case['xor_mask']
        for v in case['mips'][case['mip_level']]
    ]
