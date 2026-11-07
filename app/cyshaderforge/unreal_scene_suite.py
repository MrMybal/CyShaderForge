"""Resumable renderer validation rows with independent, portable experiment snapshots."""

from collections import Counter
from contextlib import closing, ExitStack
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

from cytools_core.storage import RuntimeLock
from . import unreal, unreal_scene
from .project import confined, digest, write_json
from .history import utc, History

TERMINAL = {'passed', 'rejected_outputs', 'inconclusive'}
MAX_BYTES = 2 * 1024**3


def _read(file):
    if file.stat().st_size > 8 * 1024**2:
        raise ValueError('Scene suite manifest exceeds 8 MiB')
    return json.loads(file.read_text(encoding='utf-8-sig'))


def _identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def items_from_file(file):
    file = Path(file).resolve()
    items = _read(file)
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        raise ValueError('Expected an array of 1 through 16 scene suite rows')
    for row in items:
        for key in ('experiment', 'scene'):
            row[key] = str((file.parent / row[key]).resolve())
    return items


def create(items, destination, *, backend='d3d12', adapter=0):
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new scene suite directory')
    if backend not in ('d3d12', 'vulkan') or type(adapter) != int or not 0 <= adapter <= 32:
        raise ValueError('Invalid scene suite GPU selection')
    if not 1 <= len(items) <= 16:
        raise ValueError('A scene suite requires 1 through 16 explicit rows')
    rows = []
    identifiers = set()
    total = 0
    for item in items:
        identifier = item['id']
        if not re.fullmatch('[A-Za-z0-9_-]{1,64}', identifier) or identifier in identifiers:
            raise ValueError('Invalid or duplicate scene suite row id')
        identifiers.add(identifier)
        root = Path(item['experiment']).resolve()
        scene_file = Path(item['scene']).resolve()
        if destination.is_relative_to(root) or destination.is_relative_to(scene_file.parent):
            raise ValueError('Suite destination overlaps an input')
        data = unreal.report(root)
        scene = unreal_scene.load(scene_file)
        nodes = {node['id']: node for node in data['variants']}
        variant = item['variant']
        probe = item['probe_variant']
        baseline = data['baseline']
        if probe in (variant, baseline):
            raise ValueError('Every suite row requires a separate coverage probe')
        for selected in (baseline, variant, probe):
            node = nodes.get(selected)
            if not node or node['status'] != 'compiled':
                raise ValueError('Compile the original, candidate and probe before creating a suite')
        capture = data['capture']
        original = nodes[baseline]['result']['compilation']
        if capture['engine_version'] != scene['engine_version']:
            raise ValueError('Suite scene/experiment engine versions differ')
        if ('vulkan' if 'VULKAN' in capture['selection']['shader_format'] else 'd3d12') != backend:
            raise ValueError('Suite backend differs from the captured shader format')
        if original['output_hash'].lower() != unreal_scene.resident(scene, capture['selection']).lower():
            raise ValueError('Suite original differs from the resident shader')
        if any(nodes[v]['result']['compilation']['bindings'] != original['bindings'] for v in (variant, probe)):
            raise ValueError('Suite requires identical binding ABI')
        if nodes[probe]['result']['compilation']['output_hash'] == original['output_hash']:
            raise ValueError('Suite coverage probe has the original code')
        for file in root.rglob('*'):
            if file.is_symlink():
                raise ValueError('Experiment snapshots must not contain symbolic links')
            if file.is_file():
                total += file.stat().st_size
        total += sum(confined(scene_file.parent, r['file']).stat().st_size for r in scene['assets'])
        if total > MAX_BYTES:
            raise ValueError('Scene suite snapshots exceed 2 GiB')
        rows.append(
            {
                'id': identifier,
                'experiment': root,
                'scene': scene_file,
                'variant': variant,
                'probe_variant': probe,
                'context_id': capture['context_id'],
                'engine_version': capture['engine_version'],
                'selection': capture['selection'],
                'variant_source_sha256': nodes[variant]['source_sha256'],
                'probe_source_sha256': nodes[probe]['source_sha256'],
            }
        )
    if len({r['engine_version'] for r in rows}) != 1:
        raise ValueError('A scene suite requires one exact engine build')
    destination.mkdir(parents=True)
    plan = []
    for row in rows:
        folder = destination / 'items' / row['id']
        unreal.snapshot(row['experiment'], folder / 'experiment')
        saved = unreal_scene.snapshot(row['scene'], folder / 'scene')
        plan.append(
            {
                **row,
                'experiment': (folder / 'experiment').relative_to(destination).as_posix(),
                'scene': saved.relative_to(destination).as_posix(),
                'scene_sha256': digest(saved),
            }
        )
    write_json(
        destination / 'plan.json',
        {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.SceneSuitePlan',
            'backend': backend,
            'adapter': adapter,
            'items': plan,
        },
    )
    write_json(
        destination / 'suite.json',
        {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.SceneSuite',
            'plan_sha256': digest(destination / 'plan.json'),
            'items': [{'id': r['id'], 'state': 'pending', 'attempts': []} for r in plan],
        },
    )
    return inspect(destination)


def _load(root):
    root = Path(root).resolve()
    state = _read(root / 'suite.json')
    plan = _read(root / 'plan.json')
    if (
        state.get('schemaVersion') != 1
        or state.get('kind') != 'CyShaderForge.SceneSuite'
        or state.get('plan_sha256') != digest(root / 'plan.json')
    ):
        raise ValueError('Invalid or changed scene suite plan')
    if (
        plan.get('schemaVersion') != 1
        or plan.get('kind') != 'CyShaderForge.SceneSuitePlan'
        or not 1 <= len(plan['items']) <= 16
    ):
        raise ValueError('Invalid scene suite plan')
    if (
        plan.get('backend') not in ('d3d12', 'vulkan')
        or type(plan.get('adapter')) != int
        or not 0 <= plan['adapter'] <= 32
    ):
        raise ValueError('Invalid scene suite GPU selection')
    if len(state['items']) != len(plan['items']) or len({r['id'] for r in plan['items']}) != len(plan['items']):
        raise ValueError('Scene suite row list changed')
    evidence = {}
    for row, item in zip(plan['items'], state['items']):
        if row['id'] != item['id'] or item['state'] not in (*TERMINAL, 'error', 'running', 'pending'):
            raise ValueError('Scene suite state differs from its plan')
        experiment = confined(root, row['experiment'])
        scene_file = confined(root, row['scene'])
        if digest(scene_file) != row['scene_sha256']:
            raise ValueError('Scene suite scene changed')
        scene = unreal_scene.load(scene_file)
        data = unreal.report(experiment)
        if (
            data['capture']['context_id'] != row['context_id']
            or data['capture']['selection'] != row['selection']
            or data['capture']['engine_version'] != row['engine_version']
        ):
            raise ValueError('Scene suite captured identity changed')
        nodes = {node['id']: node for node in data['variants']}
        if (
            nodes[row['variant']]['source_sha256'] != row['variant_source_sha256']
            or nodes[row['probe_variant']]['source_sha256'] != row['probe_source_sha256']
        ):
            raise ValueError('Scene suite candidate/probe identity changed')
        records = {r['id']: r for r in nodes[row['variant']]['result'].get('host_validations', [])}
        seen = set()
        validations = set()
        for attempt in item['attempts']:
            if attempt['id'] in seen:
                raise ValueError('Duplicate scene suite attempt')
            seen.add(attempt['id'])
            if attempt['state'] not in (*TERMINAL, 'running', 'interrupted', 'cancelled', 'error'):
                raise ValueError('Invalid scene suite attempt')
            if attempt['state'] in TERMINAL:
                record = records.get(attempt['validation_id'])
                if attempt['validation_id'] in validations:
                    raise ValueError('Duplicate scene suite validation')
                validations.add(attempt['validation_id'])
                if (
                    not record
                    or record['state'] != attempt['state']
                    or record['probe_variant'] != row['probe_variant']
                    or record['scene_context'] != scene
                ):
                    raise ValueError('Suite verdict does not match independently verified scene evidence')
                if record['requested_adapter'] != plan['adapter'] or record['receipt']['backend'] != (
                    'D3D12' if plan['backend'] == 'd3d12' else 'Vulkan'
                ):
                    raise ValueError('Suite GPU request differs from its evidence')
                if attempt.get('configuration_id') != _identity(
                    {
                        'engine_version': row['engine_version'],
                        'backend': record['receipt']['backend'],
                        'hardware': record['receipt']['hardware'],
                    }
                ):
                    raise ValueError('Suite configuration identity changed')
                evidence[row['id'], attempt['id']] = record
        if item['state'] in TERMINAL and (not item['attempts'] or item['attempts'][-1]['state'] != item['state']):
            raise ValueError('Suite terminal state has no matching attempt')
    return root, plan, state, evidence


def inspect(root):
    root, plan, state, evidence = _load(root)
    configurations = {}
    for row, item in zip(plan['items'], state['items']):
        for attempt in item['attempts']:
            if attempt['state'] not in TERMINAL:
                continue
            record = evidence[row['id'], attempt['id']]
            cell = configurations.setdefault(
                attempt['configuration_id'],
                {
                    'configuration_id': attempt['configuration_id'],
                    'engine_version': row['engine_version'],
                    'backend': record['receipt']['backend'],
                    'hardware': record['receipt']['hardware'],
                    'rows': [],
                },
            )
            cell['rows'].append(
                {
                    'id': row['id'],
                    'context_id': row['context_id'],
                    'selection': row['selection'],
                    'state': attempt['state'],
                    'validation_id': attempt['validation_id'],
                }
            )
    return {
        'directory': str(root),
        'suite': state,
        'plan': plan,
        'counts': dict(Counter(r['state'] for r in state['items'])),
        'finished': all(r['state'] in TERMINAL for r in state['items']),
        'configurations': list(configurations.values()),
        'benchmarked': False,
        'gain_claim': None,
        'scope': 'Only explicitly listed variants/scenes and observed hardware configurations; no whole-project shader coverage or cook authorization',
    }


def _prepare_mutation(root):
    manifest = root / 'checksums.json'
    if not manifest.exists():
        return
    for name, expected in _read(manifest).items():
        if digest(confined(root, name)) != expected:
            raise ValueError('Exported scene suite changed before resume')
    receipts = root / 'export-receipts'
    receipts.mkdir(exist_ok=True)
    shutil.copyfile(manifest, receipts / (uuid.uuid4().hex + '.json'))
    manifest.unlink()


def run(context, root, worker, engine, host_project, *, max_items=16, retry_errors=False):
    root = Path(root).resolve()
    if type(max_items) != int or not 1 <= max_items <= 16:
        raise ValueError('Invalid maximum scene suite size')
    with closing(RuntimeLock(root / 'suite.lock.sqlite3')):
        root, plan, state, _ = _load(root)
        completed = 0
        for row, item in zip(plan['items'], state['items']):
            if item['state'] == 'running':
                _prepare_mutation(root)
                item['attempts'][-1].update(state='interrupted', finished=utc())
                item['state'] = 'pending'
                write_json(root / 'suite.json', state)
            if item['state'] != 'pending' and not (retry_errors and item['state'] == 'error'):
                continue
            if completed >= max_items:
                break
            context.cancellation.check()
            _prepare_mutation(root)
            attempt = {'id': uuid.uuid4().hex, 'state': 'running', 'started': utc()}
            item['attempts'].append(attempt)
            item['state'] = 'running'
            write_json(root / 'suite.json', state)
            try:
                result = unreal_scene.validate(
                    context,
                    confined(root, row['experiment']),
                    row['variant'],
                    row['probe_variant'],
                    confined(root, row['scene']),
                    worker,
                    engine,
                    host_project,
                    backend=plan['backend'],
                    adapter=plan['adapter'],
                )
                record = result['validation']
                item['state'] = record['state']
                attempt.update(
                    state=record['state'],
                    validation_id=record['id'],
                    configuration_id=_identity(
                        {
                            'engine_version': row['engine_version'],
                            'backend': record['receipt']['backend'],
                            'hardware': record['receipt']['hardware'],
                        }
                    ),
                )
            except Exception as error:
                cancelled = getattr(error, 'code', '') == 'Cancelled'
                item['state'] = 'pending' if cancelled else 'error'
                attempt.update(state='cancelled' if cancelled else 'error', error=str(error), finished=utc())
                write_json(root / 'suite.json', state)
                if getattr(error, 'code', '') in ('Cancelled', 'Timeout'):
                    raise
            attempt['finished'] = utc()
            completed += 1
            write_json(root / 'suite.json', state)
            context.progress(
                100 * completed / min(max_items, len(state['items'])),
                currentStep=f'Unreal scene suite: {completed} attempted',
            )
    return inspect(root)


def export(root, destination):
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError('Choose a new scene suite export outside the suite')
    with closing(RuntimeLock(root / 'suite.lock.sqlite3')), ExitStack() as locks:
        _, plan, state, _ = _load(root)
        if any(r['state'] == 'running' for r in state['items']):
            raise ValueError('Resume the interrupted scene suite before exporting')
        databases = {}
        for row in sorted(plan['items'], key=lambda r: r['experiment']):
            experiment = confined(root, row['experiment'])
            locks.enter_context(closing(RuntimeLock(experiment / 'experiment.lock.sqlite3')))
            databases[row['id']] = locks.enter_context(History(experiment, writable=False))
        shutil.copytree(
            root, destination, ignore=shutil.ignore_patterns('*.sqlite3-wal', '*.sqlite3-shm', '*.lock.sqlite3*')
        )
        for row in plan['items']:
            with closing(sqlite3.connect(confined(destination, row['experiment']) / 'history.sqlite3')) as database:
                databases[row['id']].db.backup(database)
        inspect(destination)
        write_json(
            destination / 'checksums.json',
            {
                p.relative_to(destination).as_posix(): digest(p)
                for p in sorted(destination.rglob('*'))
                if p.is_file() and p != destination / 'checksums.json'
            },
        )
    return {'directory': str(destination), 'manifest': str(destination / 'suite.json')}
