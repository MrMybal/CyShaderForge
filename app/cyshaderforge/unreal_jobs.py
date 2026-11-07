"""Bounded native/debug job inventories and restartable compile-only batches."""

from collections import Counter
from pathlib import Path
import hashlib
import json
import re
import shutil
import sqlite3
import uuid
from cytools_core.storage import RuntimeLock
from .history import History, utc
from .project import confined, digest, write_json
from . import unreal


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _inventory(file):
    file = Path(file).resolve()
    if file.stat().st_size > 8 * 1024**2:
        raise ValueError('Unreal capture index exceeds 8 MiB')
    catalog = json.loads(file.read_text(encoding='utf-8-sig'))
    if not re.match(r'^5\.[5-8]\.\d+-', catalog.get('engine_version', '')):
        raise ValueError('Expected an Unreal 5.5 through 5.8 capture index')
    if catalog.get('kind') == 'CyShaderForge.UnrealCaptureIndex':
        return _native_inventory(file, catalog)
    dumps = catalog.get('debug_dumps', [])
    if not dumps or len(dumps) > 4096:
        raise ValueError('Capture index must list between 1 and 4096 debug dumps')
    jobs = []
    errors = []
    seen = set()
    total = 0
    for row in dumps:
        try:
            source = confined(file.parent, row['file'])
            size = source.stat().st_size
            total += size
            if size > 64 * 1024**2 or total > 1024**3:
                raise ValueError('Capture debug source size limit exceeded')
            selection = unreal.describe_debug_dump(source, row.get('origin', ''), catalog)
            selection.pop('source')
            sha = digest(source)
            identifier = _hash({'selection': selection, 'sha256': sha})
            if identifier in seen:
                continue
            seen.add(identifier)
            jobs.append(
                {
                    'id': identifier,
                    'selection': selection,
                    'file': row['file'],
                    'sha256': sha,
                    'origin': row.get('origin', ''),
                }
            )
        except (ValueError, OSError, KeyError) as exc:
            errors.append({'file': row.get('file', ''), 'error': str(exc)})
    return {
        'index': str(file),
        'sha256': digest(file),
        'engine_version': catalog['engine_version'],
        'material': catalog.get('material', ''),
        'jobs': jobs,
        'errors': errors,
    }


def _selection(capture):
    selected = capture['selection']
    return {
        **{
            k: selected.get(k, '')
            for k in ('shader_format', 'stage', 'entry', 'shader_type', 'family', 'vertex_factory')
        },
        **({'shader_pipeline': selected['shader_pipeline']} if selected.get('shader_pipeline') else {}),
        'permutation': selected.get('permutation_id', 0),
    }


def _native_inventory(file, index):
    from jsonschema import Draft202012Validator

    schema = json.loads(
        (Path(__file__).parent / 'schemas/unreal-capture-index-v1.schema.json').read_text(encoding='utf8')
    )
    invalid = list(Draft202012Validator(schema).iter_errors(index))
    if invalid:
        raise ValueError('Invalid native capture index: ' + invalid[0].message)
    if index.get('selection_sha256') and digest(file.parent / 'selection.json') != index['selection_sha256']:
        raise ValueError('Immutable selection plan changed')
    rows = index.get('captures', [])
    if index.get('schemaVersion') != 1 or len(rows) > 4096:
        raise ValueError('Invalid native capture index')
    jobs = []
    errors = list(index.get('errors', []))
    seen = set()
    total = 0
    for row in rows:
        try:
            manifest = confined(file.parent, row['file'])
            if manifest.name != 'capture.json' or digest(manifest) != row['sha256']:
                raise ValueError('Native capture manifest hash mismatch')
            capture = unreal.load_capture(manifest.parent)
            if capture['engine_version'] != index['engine_version']:
                raise ValueError('Mixed engine builds in capture index')
            selection = _selection(capture)
            if row.get('requested') and any(selection.get(k) != v for k, v in row['requested'].items()):
                raise ValueError('Native selection differs from request')
            total += sum(confined(manifest.parent, p).stat().st_size for p in capture['files'])
            if total > 1024**3:
                raise ValueError('Capture index exceeds 1 GiB')
            identifier = _hash({'selection': selection, 'context_id': capture['context_id'], 'files': capture['files']})
            if identifier in seen:
                continue
            seen.add(identifier)
            jobs.append(
                {
                    'id': identifier,
                    'selection': selection,
                    'source_kind': 'native_capture',
                    'file': row['file'],
                    'sha256': row['sha256'],
                    'origin': row['file'],
                }
            )
        except (ValueError, OSError, KeyError) as exc:
            errors.append({'file': row.get('file', ''), 'error': str(exc)})
    return {
        'index': str(file),
        'sha256': digest(file),
        'engine_version': index['engine_version'],
        'material': '',
        'jobs': jobs,
        'errors': errors,
        'capture_completed': index.get('completed', False),
    }


def coverage(jobs):
    """Only observed cells; counts never imply coverage of an entire registered stage."""
    cells = {}
    for row in jobs:
        s = row['selection']
        key = tuple(s[k] for k in ('shader_format', 'family', 'stage'))
        cell = cells.setdefault(
            key, {'shader_format': key[0], 'family': key[1], 'stage': key[2], 'jobs': 0, 'states': {}}
        )
        cell['jobs'] += 1
        state = row.get('state', 'captured')
        cell['states'][state] = cell['states'].get(state, 0) + 1
    return {
        'cells': [cells[k] for k in sorted(cells)],
        'scope': 'Observed selections and compilation states only; no output validation or performance claim',
    }


def inventory(
    file, *, query='', family='', stage='', shader_type='', vertex_factory='', permutation=None, limit=100, offset=0
):
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('Invalid inventory page bounds')
    result = _inventory(file)
    jobs = [
        r
        for r in result['jobs']
        if all(
            not value or r['selection'][key] == value
            for key, value in (
                ('family', family),
                ('stage', stage),
                ('shader_type', shader_type),
                ('vertex_factory', vertex_factory),
            )
        )
        and (permutation is None or r['selection']['permutation'] == permutation)
        and (not query or query.casefold() in json.dumps(r['selection']).casefold())
    ]
    return {
        **result,
        'jobs': jobs[offset : offset + limit],
        'total': len(jobs),
        'offset': offset,
        'coverage': coverage(jobs),
        'next_offset': offset + limit if offset + limit < len(jobs) else None,
        'scope': 'Observed compiler jobs; executable workloads must be provided separately',
    }


def create_batch(index, job_ids, destination):
    data = _inventory(index)
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new Unreal batch directory')
    if not 1 <= len(job_ids) <= 64 or len(set(job_ids)) != len(job_ids):
        raise ValueError('Select 1 to 64 distinct observed job IDs')
    by_id = {r['id']: r for r in data['jobs']}
    if any(k not in by_id for k in job_ids):
        raise ValueError('Unknown observed job ID')
    manifest = {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealBatch',
        'created': utc(),
        'engine_version': data['engine_version'],
        'index_sha256': data['sha256'],
        'material': data['material'],
        'jobs': [],
        'scope': 'Independent native compilation jobs; no output validation, scene replay, benchmark or gain claim',
    }
    destination.mkdir(parents=True)
    shutil.copyfile(index, destination / 'index.json')
    original = json.loads(Path(index).read_text(encoding='utf-8-sig'))
    if original.get('material_context') and any(
        by_id[k]['selection']['shader_type']
        in (
            'FCysfMaterialPreviewPS',
            'FCysfMaterialTexturePS',
            'FCysfMaterialMipPS',
            'FCysfMaterialTrilinearPS',
            'FCysfMaterialArrayPS',
        )
        for k in job_ids
    ):
        from .unreal_material_dependencies import snapshot

        manifest['material_context'] = snapshot(original['material_context'], Path(index).resolve().parent, destination)
    for key in job_ids:
        row = by_id[key]
        native = row.get('source_kind') == 'native_capture'
        relative = f'jobs/{key}/capture/capture.json' if native else f'jobs/{key}/input.usf'
        target = confined(destination, relative)
        target.parent.mkdir(parents=True)
        source = confined(Path(index).resolve().parent, row['file'])
        shutil.copyfile(source, target)
        if native:
            capture = unreal.load_capture(source.parent)
            for name in capture['files']:
                file = confined(target.parent, name)
                file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(confined(source.parent, name), file)
        manifest['jobs'].append({**row, 'file': relative, 'state': 'pending', 'attempts': []})
    write_json(destination / 'batch.json', manifest)
    return inspect(destination)


def _load(root):
    root = Path(root).resolve()
    data = json.loads((root / 'batch.json').read_text(encoding='utf8'))
    if data.get('schemaVersion') != 1 or data.get('kind') != 'CyShaderForge.UnrealBatch':
        raise ValueError('Not an Unreal batch v1')
    from jsonschema import Draft202012Validator

    schema = json.loads((Path(__file__).parent / 'schemas/unreal-batch-v1.schema.json').read_text(encoding='utf8'))
    errors = list(Draft202012Validator(schema).iter_errors(data))
    if errors:
        raise ValueError('Invalid Unreal batch manifest: ' + errors[0].message)
    if digest(root / 'index.json') != data['index_sha256']:
        raise ValueError('Batch source index changed')
    if (
        data.get('material_context')
        and digest(confined(root, data['material_context']['asset_file'])) != data['material_context']['asset_sha256']
    ):
        raise ValueError('Immutable batch material asset changed')
    if data.get('material_context'):
        original = json.loads((root / 'index.json').read_text(encoding='utf-8-sig')).get('material_context', {})
        from .unreal_material_dependencies import identity, verify

        if identity(data['material_context']) != identity(original):
            raise ValueError('Immutable batch material context or inputs changed')
        verify(root, data['material_context'])
        from . import unreal_material_texture as textures

        if original.get('asset_path') in textures.ASSETS:
            textures.resources(root, data['material_context'])
        from .unreal_material_inputs import ASSET, validate

        if original.get('asset_path') == ASSET:
            validate(original.get('input_suite'))
    if not 1 <= len(data['jobs']) <= 64:
        raise ValueError('Invalid batch job count')
    seen = set()
    for job in data['jobs']:
        if job['id'] in seen or not re.fullmatch('[a-f0-9]{64}', job['id']):
            raise ValueError('Invalid batch job identity')
        seen.add(job['id'])
        if digest(confined(root, job['file'])) != job['sha256']:
            raise ValueError('Immutable batch source changed')
        if job.get('source_kind') == 'native_capture':
            capture = unreal.load_capture(confined(root, job['file']).parent)
            if capture['engine_version'] != data['engine_version'] or _selection(capture) != job['selection']:
                raise ValueError('Native batch selection changed')
        for attempt in job['attempts']:
            confined(root, attempt['directory'])
            if attempt.get('experiment'):
                experiment = confined(root, attempt['experiment'])
                if (experiment / 'history.sqlite3').is_file():
                    unreal.report(experiment)
    return root, data


def inspect(root):
    root, data = _load(root)
    counts = Counter(j['state'] for j in data['jobs'])
    return {
        'directory': str(root),
        'batch': data,
        'counts': dict(counts),
        'coverage': coverage(data['jobs']),
        'finished': all(j['state'] in ('compiled', 'rejected_compile') for j in data['jobs']),
    }


def run(context, root, worker, engine, host_project, *, max_jobs=64, retry_errors=False):
    root = Path(root).resolve()
    if not 1 <= max_jobs <= 64:
        raise ValueError('Invalid maximum batch size')
    lock = RuntimeLock(root / 'batch.lock.sqlite3')
    try:
        root, data = _load(root)
        completed = 0
        for job in data['jobs']:
            if job['state'] == 'running':
                job['attempts'][-1].update(state='interrupted', finished=utc())
                job['state'] = 'pending'
            if job['state'] != 'pending' and not (retry_errors and job['state'] == 'error'):
                continue
            if completed >= max_jobs:
                break
            context.cancellation.check()
            relative = f"jobs/{job['id']}/attempt-{uuid.uuid4().hex[:12]}"
            directory = confined(root, relative)
            attempt = {'id': uuid.uuid4().hex, 'directory': relative, 'state': 'running', 'started': utc()}
            job['attempts'].append(attempt)
            job['state'] = 'running'
            write_json(root / 'batch.json', data)
            try:
                capture_root = confined(root, job['file']).parent
                if job.get('source_kind') != 'native_capture':
                    response = worker.run(
                        context,
                        {
                            'action': 'ImportDebug',
                            'engine': str(engine),
                            'host_project': str(host_project),
                            'destination': str(directory / 'capture'),
                            'source': str(confined(root, job['file'])),
                            **job['selection'],
                        },
                    )
                    if not response.get('ok'):
                        raise ValueError(response.get('error', 'Job capture failed'))
                    capture_root = directory / 'capture'
                    if job['selection']['shader_type'] in (
                        'FCysfMaterialPreviewPS',
                        'FCysfMaterialTexturePS',
                        'FCysfMaterialMipPS',
                        'FCysfMaterialTrilinearPS',
                        'FCysfMaterialArrayPS',
                    ) and data.get('material_context'):
                        unreal.attach_material_context(capture_root, data['material_context'], root)
                capture = unreal.load_capture(capture_root)
                if capture['engine_version'] != data['engine_version']:
                    raise ValueError('Batch requires the exact captured engine build')
                actual = _selection(capture)
                if any(actual[k] != v for k, v in job['selection'].items() if k != 'shader_type' or v):
                    raise ValueError('Imported selection differs from selected observed job')
                experiment = directory / 'experiment'
                unreal.create(context, capture_root, experiment)
                attempt['experiment'] = experiment.relative_to(root).as_posix()
                result = unreal.compile_reference(context, experiment, worker, engine, host_project)
                attempt['state'] = 'compiled' if result['compiled'] else 'rejected_compile'
                job['state'] = attempt['state']
            except Exception as exc:
                job['state'] = 'error'
                attempt.update(state='error', error=str(exc))
                attempt['finished'] = utc()
                write_json(root / 'batch.json', data)
                if getattr(exc, 'code', '') in ('Cancelled', 'Timeout'):
                    raise
            attempt['finished'] = utc()
            completed += 1
            write_json(root / 'batch.json', data)
            context.progress(
                100 * completed / min(max_jobs, len(data['jobs'])), currentStep=f"Unreal batch: {completed} attempted"
            )
    finally:
        lock.close()
    return inspect(root)


def export(root, destination):
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError('Choose a new batch export directory outside the batch')
    lock = RuntimeLock(root / 'batch.lock.sqlite3')
    try:
        _, data = _load(root)
        if any(j['state'] == 'running' for j in data['jobs']):
            raise ValueError('Resume or finish interrupted batch before export')
        shutil.copytree(
            root, destination, ignore=shutil.ignore_patterns('*.sqlite3-wal', '*.sqlite3-shm', '*.lock.sqlite3*')
        )
        for job in data['jobs']:
            for attempt in job['attempts']:
                if not attempt.get('experiment'):
                    continue
                with History(confined(root, attempt['experiment']), writable=False) as h:
                    target = sqlite3.connect(confined(destination, attempt['experiment']) / 'history.sqlite3')
                    try:
                        h.db.backup(target)
                    finally:
                        target.close()
        inspect(destination)
        write_json(
            destination / 'checksums.json',
            {
                p.relative_to(destination).as_posix(): digest(p)
                for p in sorted(destination.rglob('*'))
                if p.is_file() and p != destination / 'checksums.json'
            },
        )
    finally:
        lock.close()
    return {'directory': str(destination), 'manifest': str(destination / 'batch.json')}
