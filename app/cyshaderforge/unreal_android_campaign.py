"""Prepared, portable mixed Quest campaigns; execution never invokes a compiler."""

from collections import Counter
from contextlib import closing, ExitStack
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import uuid

from cytools_core.storage import RuntimeLock
from jsonschema import Draft202012Validator
from . import unreal, unreal_android
from .unreal_android_campaign_workloads import workload, kind
from .history import History, utc
from .project import confined, digest, write_json

TERMINAL = {'passed', 'rejected_outputs', 'inconclusive'}
MAX_BYTES = 8 * 1024**3
SCOPE = (
    'Explicit compiled mobile Material vertex/pixel, declared uint32 buffer/texture compute and legacy Global compute rows only; '
    'retained evidence is labelled separately from new trials. No performance gain, '
    'whole-project coverage or production cook authorization.'
)


def _read(file):
    if file.stat().st_size > 8 * 1024**2:
        raise ValueError('Android campaign manifest exceeds 8 MiB')
    return json.loads(file.read_text(encoding='utf-8-sig'))


def _identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def items_schema():
    return _read(Path(__file__).parent / 'schemas/unreal-android-campaign-items-v1.schema.json')


def items_from_file(file):
    file = Path(file).resolve()
    items = _read(file)
    if not isinstance(items, list):
        raise ValueError('Expected an array of Android campaign rows')
    for row in items:
        if not isinstance(row, dict):
            raise ValueError('Expected Android campaign row objects')
        for key in ('experiment', 'apk', 'baseline_apk', 'candidate_apk'):
            if key in row:
                row[key] = str((file.parent / row[key]).resolve())
        if 'scene_plan_file' in row:
            if 'scene_plan' in row:
                raise ValueError('Choose scene_plan or scene_plan_file')
            from .unreal_android_scene_plan import load

            row['scene_plan'] = load((file.parent / row.pop('scene_plan_file')).resolve())
        if 'compute_plan_file' in row:
            if 'compute_plan' in row:
                raise ValueError('Choose compute_plan or compute_plan_file')
            from .unreal_compute_plan import load_any as load

            row['compute_plan'] = load((file.parent / row.pop('compute_plan_file')).resolve())
    Draft202012Validator(items_schema()).validate(items)
    return items


def _request(root, row, identities):
    with History(root, writable=False) as history:
        capture = unreal.verify(history)
        request = workload(row).prepare(history, capture, row, identities)
    return capture, request


def _record(root, row, data, validation_id):
    node = next(n for n in data['variants'] if n['id'] == row['variant'])
    records = [r for r in node['result'].get(workload(row).validation_key, []) if r['id'] == validation_id]
    if len(records) != 1 or records[0]['state'] not in TERMINAL:
        raise ValueError('Campaign verdict requires one independently verified terminal validation')
    record = records[0]
    workload(row).check_record(root, row, data, record)
    return record


def _configuration(row, record):
    return workload(row).configuration(row, record)


def _files(root):
    for file in root.rglob('*'):
        if file.is_symlink() or getattr(file, 'is_junction', lambda: False)():
            raise ValueError('Campaign inputs must not contain symbolic links or junctions')
        if file.is_file():
            yield file


def create(items, destination):
    Draft202012Validator(items_schema()).validate(items)
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new Android campaign directory')
    prepared = []
    identifiers = set()
    apks = {}
    total = 0
    for item in items:
        if item['id'] in identifiers:
            raise ValueError('Duplicate Android campaign row id')
        identifiers.add(item['id'])
        root = Path(item['experiment']).resolve()
        identities = {}
        paths = {}
        if destination.is_relative_to(root) or root.is_relative_to(destination):
            raise ValueError('Campaign destination overlaps an input')
        for field in workload(item).apk_fields:
            apk = Path(item[field]).resolve()
            paths[field] = apk
            if apk.is_relative_to(destination):
                raise ValueError('Campaign destination overlaps an input')
            if apk not in apks:
                apks[apk] = unreal_android.inspect_apk(apk)
            identities[field] = apks[apk]
        capture, request = _request(root, item, identities)
        row = {
            **item,
            'kind': kind(item),
            'request': request,
            'selection': capture['selection'],
            'apk_identities': identities,
        }
        if kind(row) == 'material_scene':
            row['apk_identity'] = identities['apk']
        data = unreal.report(root)
        if item.get('validation_id'):
            _record(root, row, data, item['validation_id'])
        total += sum(p.stat().st_size for p in _files(root))
        prepared.append((root, paths, row))
    total += sum(
        next(p for p, i in apks.items() if i['apk_sha256'] == sha).stat().st_size
        for sha in {i['apk_sha256'] for i in apks.values()}
    )
    if total > MAX_BYTES:
        raise ValueError('Android campaign snapshots exceed 8 GiB')
    if len({r['request']['engine_version'] for _, _, r in prepared}) != 1:
        raise ValueError('An Android campaign requires one exact engine build')
    frozen = []
    for _, _, row in prepared:
        saved = {**row, 'experiment': 'items/' + row['id'] + '/experiment'}
        for field in workload(row).apk_fields:
            saved[field] = 'apks/' + row['apk_identities'][field]['apk_sha256'] + '.apk'
        frozen.append(saved)
    if (
        len(
            json.dumps(
                {'schemaVersion': 1, 'kind': 'CyShaderForge.AndroidCampaignPlan', 'items': frozen},
                indent=2,
                ensure_ascii=False,
            ).encode('utf8')
        )
        > 8 * 1024**2
    ):
        raise ValueError('Campaign plan exceeds 8 MiB; reduce inline fixtures or split the campaign')
    destination.mkdir(parents=True)
    (destination / 'apks').mkdir()
    rows = []
    states = []
    for root, paths, row in prepared:
        folder = destination / 'items' / row['id'] / 'experiment'
        unreal.snapshot(root, folder)
        if row['request'].get('scene_plan'):
            write_json(folder.parent / 'scene-plan.json', row['request']['scene_plan'])
        if row['request'].get('compute_plan'):
            write_json(folder.parent / 'compute-plan.json', row['request']['compute_plan'])
        saved = {**row, 'experiment': folder.relative_to(destination).as_posix()}
        for field, apk in paths.items():
            sha = row['apk_identities'][field]['apk_sha256']
            copied = destination / 'apks' / (sha + '.apk')
            if not copied.exists():
                shutil.copyfile(apk, copied)
            if digest(copied) != sha:
                raise ValueError('APK changed while preparing campaign')
            saved[field] = copied.relative_to(destination).as_posix()
        rows.append(saved)
        item = {'id': row['id'], 'state': 'pending', 'attempts': []}
        if row.get('validation_id'):
            record = _record(folder, row, unreal.report(folder), row['validation_id'])
            item.update(
                state=record['state'],
                attempts=[
                    {
                        'id': uuid.uuid4().hex,
                        'state': record['state'],
                        'validation_id': record['id'],
                        'configuration_id': _identity(_configuration(row, record)),
                        'origin': 'retained',
                        'started': utc(),
                        'finished': utc(),
                        'evidence_created': record['created'],
                    }
                ],
            )
        states.append(item)
    write_json(
        destination / 'plan.json', {'schemaVersion': 1, 'kind': 'CyShaderForge.AndroidCampaignPlan', 'items': rows}
    )
    write_json(
        destination / 'campaign.json',
        {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.AndroidCampaign',
            'plan_sha256': digest(destination / 'plan.json'),
            'items': states,
        },
    )
    return inspect(destination)


def _checksums(root):
    manifest = root / 'checksums.json'
    if not manifest.exists():
        return
    for name, expected in _read(manifest).items():
        if digest(confined(root, name)) != expected:
            raise ValueError('Exported Android campaign changed')


def _load(root):
    root = Path(root).resolve()
    _checksums(root)
    state = _read(root / 'campaign.json')
    plan = _read(root / 'plan.json')
    if (
        state.get('schemaVersion') != 1
        or state.get('kind') != 'CyShaderForge.AndroidCampaign'
        or state.get('plan_sha256') != digest(root / 'plan.json')
        or plan.get('schemaVersion') != 1
        or plan.get('kind') != 'CyShaderForge.AndroidCampaignPlan'
        or not 1 <= len(plan['items']) <= 16
    ):
        raise ValueError('Invalid or changed Android campaign plan')
    if len(state['items']) != len(plan['items']) or len({r['id'] for r in plan['items']}) != len(plan['items']):
        raise ValueError('Android campaign row list changed')
    apks = {}
    evidence = {}
    for row, item in zip(plan['items'], state['items']):
        if row['id'] != item['id'] or item['state'] not in (*TERMINAL, 'pending', 'running', 'error'):
            raise ValueError('Invalid Android campaign state')
        experiment = confined(root, row['experiment'])
        identities = {}
        for field in workload(row).apk_fields:
            apk = confined(root, row[field])
            if apk not in apks:
                apks[apk] = unreal_android.inspect_apk(apk)
            identities[field] = apks[apk]
        expected = row.get('apk_identities', {'apk': row.get('apk_identity')})
        if identities != expected:
            raise ValueError('Campaign APK identity changed')
        capture, request = _request(experiment, row, identities)
        if request != row['request'] or capture['selection'] != row['selection']:
            raise ValueError('Campaign compiled inputs changed')
        if request.get('scene_plan') and _read(experiment.parent / 'scene-plan.json') != request['scene_plan']:
            raise ValueError('Campaign camera plan snapshot changed')
        if request.get('compute_plan') and _read(experiment.parent / 'compute-plan.json') != request['compute_plan']:
            raise ValueError('Campaign compute plan snapshot changed')
        data = unreal.report(experiment)
        seen = set()
        validations = set()
        for number, attempt in enumerate(item['attempts']):
            if attempt['id'] in seen or attempt['state'] not in (
                *TERMINAL,
                'running',
                'interrupted',
                'cancelled',
                'error',
            ):
                raise ValueError('Invalid or duplicate Android campaign attempt')
            seen.add(attempt['id'])
            if attempt.get('origin') not in ('run', 'retained'):
                raise ValueError('Missing campaign attempt provenance')
            if number < len(item['attempts']) - 1 and attempt['state'] in (*TERMINAL, 'running'):
                raise ValueError('A completed or active campaign attempt cannot precede another attempt')
            if attempt['state'] in TERMINAL:
                record = _record(experiment, row, data, attempt['validation_id'])
                if attempt['origin'] == 'retained' and (
                    row.get('validation_id') != record['id'] or attempt.get('evidence_created') != record['created']
                ):
                    raise ValueError('Retained campaign evidence lacks its explicit import identity')
                if record['id'] in validations or record['state'] != attempt['state']:
                    raise ValueError('Campaign verdict differs from its evidence')
                validations.add(record['id'])
                if attempt['configuration_id'] != _identity(_configuration(row, record)):
                    raise ValueError('Campaign hardware or scene configuration changed')
                evidence[row['id'], attempt['id']] = record
        last = item['attempts'][-1]['state'] if item['attempts'] else None
        if (item['state'] in (*TERMINAL, 'running', 'error') and last != item['state']) or (
            item['state'] == 'pending' and last not in (None, 'cancelled', 'interrupted')
        ):
            raise ValueError('Campaign row state has no matching attempt')
    return root, plan, state, evidence


def inspect(root):
    root, plan, state, evidence = _load(root)
    configurations = {}
    for row, item in zip(plan['items'], state['items']):
        for attempt in item['attempts']:
            if attempt['state'] not in TERMINAL:
                continue
            record = evidence[row['id'], attempt['id']]
            key = attempt['configuration_id']
            cell = configurations.setdefault(key, {'configuration_id': key, **_configuration(row, record), 'rows': []})
            cell['rows'].append(
                {
                    'id': row['id'],
                    'state': attempt['state'],
                    'origin': attempt['origin'],
                    'validation_id': record['id'],
                    'evidence_created': record['created'],
                    'selection': row['selection'],
                }
            )
    return {
        'directory': str(root),
        'campaign': state,
        'plan': plan,
        'counts': dict(Counter(i['state'] for i in state['items'])),
        'finished': all(i['state'] in TERMINAL for i in state['items']),
        'configurations': list(configurations.values()),
        'benchmarked': False,
        'gain_claim': None,
        'scope': SCOPE,
    }


def _prepare_mutation(root):
    manifest = root / 'checksums.json'
    if manifest.exists():
        _checksums(root)
        receipts = root / 'export-receipts'
        receipts.mkdir(exist_ok=True)
        shutil.copyfile(manifest, receipts / (uuid.uuid4().hex + '.json'))
        manifest.unlink()


def _limits(max_items, retry_errors):
    if type(max_items) != int or not 1 <= max_items <= 16 or type(retry_errors) != bool:
        raise ValueError('Invalid Android campaign run limits')


def _eligible(state, retry_errors):
    return state in ('pending', 'running') or (retry_errors and state == 'error')


def preview(root, *, max_items=16, retry_errors=False):
    """Verify inputs and describe the next run without creating a device worker."""
    root = Path(root).resolve()
    _limits(max_items, retry_errors)
    with closing(RuntimeLock(root / 'campaign.lock.sqlite3')):
        root, plan, state, _ = _load(root)
        items = []
        selected = []
        apks = {}
        processes = readbacks = 0
        for row, item in zip(plan['items'], state['items']):
            eligible = _eligible(item['state'], retry_errors)
            action = (
                ('run' if len(selected) < max_items else 'deferred_limit')
                if eligible
                else ('skip_error' if item['state'] == 'error' else 'skip_completed')
            )
            request = row['request']
            adapter = workload(row)
            cases = adapter.case_count(request)
            phases = adapter.readback_phases
            identities = row.get('apk_identities', {'apk': row.get('apk_identity')})
            trials = [
                {'role': role, 'apk_sha256': identities[field]['apk_sha256'], 'readbacks': cases * phases}
                for role, field in workload(row).trials(row)
            ]
            entry = {
                'id': row['id'],
                'kind': kind(row),
                'state': item['state'],
                'action': action,
                'cases': cases,
                'xr': request.get('xr', False),
                'trials': trials,
                'processes': len(trials),
                'planned_readbacks': sum(t['readbacks'] for t in trials),
            }
            items.append(entry)
            if action == 'run':
                selected.append(row['id'])
                processes += entry['processes']
                readbacks += entry['planned_readbacks']
                for identity in identities.values():
                    apks[identity['apk_sha256']] = identity
        return {
            'schemaVersion': 1,
            'kind': 'CyShaderForge.AndroidCampaignPreview',
            'directory': str(root),
            'plan_sha256': digest(root / 'plan.json'),
            'state_sha256': _identity(state),
            'max_items': max_items,
            'retry_errors': retry_errors,
            'items': items,
            'selected_ids': selected,
            'selected_count': len(selected),
            'deferred_count': sum(r['action'] == 'deferred_limit' for r in items),
            'processes': processes,
            'planned_readbacks': readbacks,
            'apks': list(apks.values()),
            'apk_bytes': sum(i['bytes'] for i in apks.values()),
            'requires_xr': any(r['xr'] and r['action'] == 'run' for r in items),
            'inputs_verified': True,
            'device_checked': False,
            'compilation_required': False,
            'benchmarked': False,
            'gain_claim': None,
            'scope': 'Verified input snapshot and planned trials only; no device readiness, runtime coverage, duration or performance claim',
        }


def run(context, root, worker, *, max_items=16, retry_errors=False):
    root = Path(root).resolve()
    _limits(max_items, retry_errors)
    with closing(RuntimeLock(root / 'campaign.lock.sqlite3')):
        root, plan, state, _ = _load(root)
        completed = 0
        for row, item in zip(plan['items'], state['items']):
            if item['state'] == 'running':
                _prepare_mutation(root)
                item['attempts'][-1].update(state='interrupted', finished=utc())
                item['state'] = 'pending'
                write_json(root / 'campaign.json', state)
            if not _eligible(item['state'], retry_errors):
                continue
            if completed >= max_items:
                break
            context.cancellation.check()
            _prepare_mutation(root)
            attempt = {'id': uuid.uuid4().hex, 'state': 'running', 'origin': 'run', 'started': utc()}
            item['attempts'].append(attempt)
            item['state'] = 'running'
            write_json(root / 'campaign.json', state)
            try:
                context.log('Quest campaign: ' + row['id'])
                context.progress(
                    100 * completed / min(max_items, len(state['items'])), currentStep='Quest campaign: ' + row['id']
                )
                result = workload(row).run(context, root, row, worker)
                record = result['validation']
                item['state'] = record['state']
                attempt.update(
                    state=record['state'],
                    validation_id=record['id'],
                    configuration_id=_identity(_configuration(row, record)),
                )
            except Exception as error:
                cancelled = getattr(error, 'code', '') == 'Cancelled'
                item['state'] = 'pending' if cancelled else 'error'
                attempt.update(state='cancelled' if cancelled else 'error', error=str(error), finished=utc())
                write_json(root / 'campaign.json', state)
                if getattr(error, 'code', '') in ('Cancelled', 'Timeout'):
                    raise
            attempt['finished'] = utc()
            completed += 1
            write_json(root / 'campaign.json', state)
            context.progress(
                100 * completed / min(max_items, len(state['items'])),
                currentStep=f'Quest campaign: {completed} attempted',
            )
    return inspect(root)


def export(root, destination):
    root = Path(root).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError('Choose a new export outside the Android campaign')
    with closing(RuntimeLock(root / 'campaign.lock.sqlite3')), ExitStack() as locks:
        _, plan, state, _ = _load(root)
        if any(i['state'] == 'running' for i in state['items']):
            raise ValueError('Resume interrupted campaign before exporting')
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
        (destination / 'checksums.json').unlink(missing_ok=True)
        inspect(destination)
        write_json(
            destination / 'checksums.json',
            {
                p.relative_to(destination).as_posix(): digest(p)
                for p in sorted(_files(destination))
                if p != destination / 'checksums.json'
            },
        )
    return {'directory': str(destination), 'manifest': str(destination / 'campaign.json')}
