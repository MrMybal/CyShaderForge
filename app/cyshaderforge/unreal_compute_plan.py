"""Bounded input buffers and exact uint32 arithmetic; no engine or UI imports."""

import json
from pathlib import Path
from jsonschema import Draft202012Validator

MAX_BYTES = 4 * 1024**2
MAX_ELEMENTS = 262144
SENTINEL = 0xCDCDCDCD


def schema():
    return json.loads(
        (Path(__file__).parent / 'schemas/unreal-buffer-compute-plan-v1.schema.json').read_text(encoding='utf8')
    )


def validate(value):
    errors = list(Draft202012Validator(schema()).iter_errors(value))
    if errors:
        raise ValueError('Invalid buffer compute plan: ' + errors[0].message)
    if type(value['schemaVersion']) != int:
        raise ValueError('Compute schema version must be an integer')
    if len({r['id'].lower() for r in value['cases']}) != len(value['cases']):
        raise ValueError('Duplicate compute case id')
    if sum(len(r['inputs']) for r in value['cases']) > MAX_ELEMENTS:
        raise ValueError('Compute plan input budget exceeded')
    for row in value['cases']:
        if any(type(v) != int for v in [*row['inputs'], row['multiplier'], row['addend'], row['xor_mask']]):
            raise ValueError('Compute inputs and parameters must be uint32 integers')
    if len(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False).encode('utf8')) > MAX_BYTES:
        raise ValueError('Compute plan exceeds 4 MiB when serialized')
    return value


def load(file):
    file = Path(file)
    if file.stat().st_size > MAX_BYTES:
        raise ValueError('Compute plan exceeds 4 MiB')
    return validate(json.loads(file.read_text(encoding='utf-8-sig')))


def expected(case):
    return [((v * case['multiplier'] + case['addend']) & 0xFFFFFFFF) ^ case['xor_mask'] for v in case['inputs']]


def load_any(file):
    """File-loader dispatch; each workload still enforces its own exact plan type."""
    file = Path(file)
    if file.stat().st_size > MAX_BYTES:
        raise ValueError('Compute plan exceeds 4 MiB')
    value = json.loads(file.read_text(encoding='utf-8-sig'))
    if isinstance(value, dict) and value.get('kind') == 'CyShaderForge.UnrealTextureComputePlan':
        from .unreal_texture_plan import validate as validate_texture

        return validate_texture(value)
    return validate(value)
