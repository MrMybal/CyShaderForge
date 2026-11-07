"""Portable, bounded camera plans for the cooked Android renderer harness."""

import json
from pathlib import Path
from jsonschema import Draft202012Validator


def schema():
    return json.loads(
        (Path(__file__).parent / 'schemas/unreal-android-scene-plan-v1.schema.json').read_text(encoding='utf8')
    )


def validate(value):
    errors = list(Draft202012Validator(schema()).iter_errors(value))
    if errors:
        raise ValueError('Invalid Android scene plan: ' + errors[0].message)
    json.dumps(value, allow_nan=False)
    cases = value['cases']
    if len({c['id'].lower() for c in cases}) != len(cases):
        raise ValueError('Duplicate Android scene case id')
    if sum(c['width'] * c['height'] for c in cases) > 1024**2:
        raise ValueError('Android scene plan exceeds one million pixels per phase')
    return value


def load(file):
    file = Path(file)
    if file.stat().st_size > 64 * 1024:
        raise ValueError('Android scene plan exceeds 64 KiB')
    return validate(json.loads(file.read_text(encoding='utf-8-sig')))
