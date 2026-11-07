"""Bounded, explicit Global Shader selections; no GPU initialization or permutation guessing."""

from pathlib import Path
import json
from jsonschema import Draft202012Validator
from . import unreal
from .history import utc
from .project import digest, write_json


def capture_set(context, selections, destination, worker, engine, host_project):
    schema = json.loads((Path(__file__).parent / 'schemas/unreal-selection-v1.schema.json').read_text(encoding='utf8'))
    plan = {'schemaVersion': 1, 'selections': selections}
    errors = list(Draft202012Validator(schema).iter_errors(plan))
    if errors:
        raise ValueError('Invalid Unreal selection: ' + errors[0].message)
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new selection capture directory')
    destination.mkdir(parents=True)
    write_json(destination / 'selection.json', plan)
    common = {'engine': str(engine), 'host_project': str(host_project)}
    response = worker.run(context, {**common, 'action': 'Catalog', 'destination': str(destination / 'catalog')})
    if not response.get('ok'):
        raise ValueError(response.get('error', 'Unreal catalog failed'))
    catalog = response['result']
    types = {t['name']: t for t in catalog['shader_types']}
    index = {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealCaptureIndex',
        'engine_version': catalog['engine_version'],
        'created': utc(),
        'selection_sha256': digest(destination / 'selection.json'),
        'completed': False,
        'captures': [],
        'errors': [],
        'outputs_validated': False,
        'benchmarked': False,
    }
    write_json(destination / 'index.json', index)
    for number, selected in enumerate(selections):
        context.cancellation.check()
        directory = destination / 'captures' / f'{number:04d}'
        try:
            shader = types.get(selected['shader_type'])
            if not shader or shader['family'] != 'global':
                raise ValueError('Selection requires a registered Global Shader type')
            if selected['permutation'] >= shader['permutation_count']:
                raise ValueError('Permutation is outside the registered domain')
            if selected['shader_format'] not in catalog.get('shader_formats', []):
                raise ValueError('Shader format is not supported by this engine installation')
            response = worker.run(
                context, {**common, **selected, 'action': 'ExportGlobal', 'destination': str(directory)}
            )
            if not response.get('ok'):
                raise ValueError(response.get('error', 'Global Shader capture failed'))
            capture = unreal.load_capture(directory)
            actual = capture['selection']
            if capture['engine_version'] != index['engine_version'] or any(
                actual.get('permutation_id' if k == 'permutation' else k) != v for k, v in selected.items()
            ):
                raise ValueError('Native capture differs from the requested selection')
            index['captures'].append(
                {
                    'file': (directory / 'capture.json').relative_to(destination).as_posix(),
                    'sha256': digest(directory / 'capture.json'),
                    'requested': selected,
                }
            )
        except Exception as exc:
            index['errors'].append({'requested': selected, 'error': str(exc)})
            write_json(destination / 'index.json', index)
            if getattr(exc, 'code', '') in ('Cancelled', 'Timeout'):
                raise
        write_json(destination / 'index.json', index)
        context.progress(
            100 * (number + 1) / len(selections), currentStep=f'Unreal selection: {number + 1}/{len(selections)}'
        )
    index.update(completed=True, finished=utc())
    write_json(destination / 'index.json', index)
    return {'directory': str(destination), 'index': str(destination / 'index.json'), 'metadata': index}
