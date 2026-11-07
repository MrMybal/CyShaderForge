"""Read-only asset inspection and explicit target-platform material capture plans."""

import json
from pathlib import Path
import re


def load_plan(source, action):
    plan = json.loads(Path(source).read_text(encoding='utf-8-sig'))
    if not isinstance(plan, dict) or plan.get('schemaVersion') != 1:
        raise ValueError('Asset plans require schemaVersion 1')
    fields = {'InspectAssets': {'assets': 512, 'maps': 32}, 'CaptureMaterialTarget': {'materials': 64}}[action]
    allowed = {'schemaVersion', *fields}
    if action == 'CaptureMaterialTarget':
        allowed.update(('target_platform', 'shader_format', 'shader_filter'))
        for field in ('target_platform', 'shader_format'):
            if not isinstance(plan.get(field), str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,127}', plan[field]):
                raise ValueError('An explicit target_platform and shader_format are required')
        shader_filter = plan.get('shader_filter', 'MobileBasePass')
        if (
            not isinstance(shader_filter, str)
            or not 1 <= len(shader_filter) <= 256
            or any(c in shader_filter for c in '\r\n\0"')
        ):
            raise ValueError('Select a nonempty compiler shader_filter')
    if set(plan) - allowed:
        raise ValueError('Unknown asset plan fields')
    total = 0
    for field, limit in fields.items():
        values = plan.get(field, [])
        if (
            not isinstance(values, list)
            or len(values) > limit
            or any(not isinstance(v, str) for v in values)
            or len(set(values)) != len(values)
        ):
            raise ValueError(f'{field} requires at most {limit} distinct Unreal object paths')
        for value in values:
            if not re.fullmatch(r'/[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_/]+(?:\.[A-Za-z0-9_]+)?', value) or '//' in value:
                raise ValueError('Use absolute saved Unreal object paths')
        total += len(values)
    if not total:
        raise ValueError('Select at least one saved asset or map')
    return plan


def capture_index(destination):
    from .project import digest, write_json
    from .unreal import load_capture

    root = Path(destination)
    report = json.loads((root / 'material-target-capture.json').read_text(encoding='utf-8-sig'))
    files = sorted((root / 'captures').glob('*/capture.json'))
    if not files:
        raise ValueError('No fresh target jobs captured; check the shader_filter and fresh shader key')
    for file in files:
        capture = load_capture(file.parent)
        if (
            capture['engine_version'] != report['engine_version']
            or capture['selection']['shader_format'] != report['shader_format']
        ):
            raise ValueError('Captured compiler job does not match the requested target')
    index = {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealCaptureIndex',
        'engine_version': report['engine_version'],
        'completed': True,
        'captures': [{'file': file.relative_to(root).as_posix(), 'sha256': digest(file)} for file in files],
        'errors': [],
        'outputs_validated': False,
        'benchmarked': False,
    }
    write_json(root / 'index.json', index)
    return index
