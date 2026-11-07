"""Bounded native compilation plans, with immutable inputs and per-job ABI checks."""

import json
from pathlib import Path
import re
import shutil
from .project import confined, digest, write_json
from .unreal import load_capture


def load_plan(source):
    file = Path(source)
    if file.stat().st_size > 16 * 1024**2:
        raise ValueError('Native compilation plan exceeds 16 MiB')
    plan = json.loads(file.read_text(encoding='utf-8-sig'))
    if (
        not isinstance(plan, dict)
        or set(plan) != {'schemaVersion', 'jobs'}
        or type(plan['schemaVersion']) is not int
        or plan['schemaVersion'] != 1
    ):
        raise ValueError('Expected a native compilation plan v1')
    jobs = plan['jobs']
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 128:
        raise ValueError('Select 1 to 128 native compilation jobs')
    seen = set()
    for job in jobs:
        if not isinstance(job, dict) or set(job) != {'id', 'capture', 'candidate'}:
            raise ValueError('Each job requires id, capture and candidate')
        name = job['id']
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', name) or name.casefold() in seen:
            raise ValueError('Use distinct portable job IDs')
        if name.upper() in {
            'CON',
            'PRN',
            'AUX',
            'NUL',
            *(f'COM{i}' for i in range(1, 10)),
            *(f'LPT{i}' for i in range(1, 10)),
        }:
            raise ValueError('Reserved Windows job ID')
        seen.add(name.casefold())
        for key in ('capture', 'candidate'):
            if not isinstance(job[key], str) or not Path(job[key]).is_absolute():
                raise ValueError('Native capture/candidate paths must be absolute')
        candidate = Path(job['candidate'])
        if not candidate.is_file() or candidate.stat().st_size > 2 * 1024**2:
            raise ValueError('Missing or oversized native candidate')
    return plan


def estimate(parameters, _backend=None, _model=None):
    total = 0
    for job in load_plan(parameters['source'])['jobs']:
        root = Path(job['capture']).resolve()
        capture = load_capture(root)
        total += Path(job['candidate']).stat().st_size
        total += sum(confined(root, name).stat().st_size for name in ['capture.json', *capture['files']])
    if total > 512 * 1024**2:
        raise ValueError('Native batch inputs exceed 512 MiB')
    return {'ramBytes': 1024**3, 'diskBytes': 128 * 1024**2 + total * 3}


def run(context, worker, source, engine, host, destination, *, function_index=None):
    source_sha = digest(Path(source))
    plan = load_plan(source)
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new native batch destination')
    # Keep everything used to compile under the permanent result directory.
    inputs = destination.parent / (destination.name + '-inputs')
    if inputs.exists():
        raise ValueError('Choose a new native batch input directory')
    inputs.mkdir(parents=True)
    jobs = []
    records = []
    total = 0
    for index, job in enumerate(plan['jobs']):
        context.cancellation.check()
        root = Path(job['capture']).resolve()
        capture = load_capture(root)
        folder = inputs / job['id']
        folder.mkdir()
        snapshot = folder / 'capture'
        snapshot.mkdir()
        for name in ['capture.json', *capture['files']]:
            original = confined(root, name)
            target = confined(snapshot, name)
            total += original.stat().st_size
            if total > 512 * 1024**2:
                raise ValueError('Native batch inputs exceed 512 MiB')
            expected = digest(original)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)
            if digest(target) != expected:
                raise ValueError('Native capture changed during snapshot')
        load_capture(snapshot)
        candidate = folder / 'candidate.hlsl'
        original = Path(job['candidate'])
        expected = digest(original)
        shutil.copyfile(original, candidate)
        total += candidate.stat().st_size
        if total > 512 * 1024**2 or digest(candidate) != expected:
            raise ValueError('Native candidate changed or batch is oversized')
        if function_index is not None:
            from .function_index import automatic

            automatic(
                function_index,
                context,
                folder / 'functions.json',
                files=[confined(snapshot, capture['source']), candidate],
                compiler_context={
                    'kind': 'unreal',
                    'capture_context_id': capture['context_id'],
                    'engine_version': capture['engine_version'],
                    'selection': capture['selection'],
                },
            )
        jobs.append({'id': job['id'], 'capture': str(snapshot), 'candidate': str(candidate)})
        records.append(
            {'id': job['id'], 'capture': str(root), 'candidate': str(original.resolve()), 'candidate_sha256': expected}
        )
        context.progress(15 * (index + 1) / len(plan['jobs']), currentStep='Snapshot native compilation inputs')
    frozen = inputs / 'plan.json'
    write_json(frozen, {'schemaVersion': 1, 'jobs': jobs})
    if digest(Path(source)) != source_sha:
        raise ValueError('Native batch plan changed during snapshot')
    receipt = inputs / 'inputs.json'
    write_json(receipt, {'source_plan_sha256': source_sha, 'jobs': records})
    result = worker.run(
        context,
        {
            'action': 'CompileBatch',
            'engine': engine,
            'host_project': host,
            'source': str(frozen),
            'destination': str(destination),
        },
    )
    report = result['result']
    if [r['id'] for r in report['jobs']] != [r['id'] for r in jobs] or not report.get('complete'):
        raise ValueError('Native batch did not finish the declared job set')
    for row, record in zip(report['jobs'], records):
        row['binding_abi_passed'] = False
        if not (row['original_compiled'] and row['candidate_compiled']):
            continue
        root = destination / row['id']
        before = json.loads((root / 'original/compilation.json').read_text(encoding='utf-8-sig'))
        after = json.loads((root / 'candidate/compilation.json').read_text(encoding='utf-8-sig'))
        row['original_compiled'] = bool(before.get('compiled'))
        row['candidate_compiled'] = bool(after.get('compiled'))
        if not row['original_compiled'] or not row['candidate_compiled']:
            continue
        if after['candidate_sha256'] != record['candidate_sha256']:
            raise ValueError('Native compiler used a different candidate')
        row['binding_abi_passed'] = before['bindings'] == after['bindings']
        row['native_binary_identical'] = before.get('artifact_sha256') == after.get('artifact_sha256')
        if before.get('compiler_context', {}).get('shader_format', '').startswith('SF_VULKAN'):
            from .spirv_metrics import inspect, compare

            try:
                row['spirv_comparison'] = compare(
                    inspect(root / 'original/shader.uebin', before['artifact_encoding']),
                    inspect(root / 'candidate/shader.uebin', after['artifact_encoding']),
                )
            except (ValueError, OSError, KeyError) as exc:
                row['spirv_metrics_error'] = str(exc)
    report['all_compiled_and_compatible'] = all(
        r['original_compiled'] and r['candidate_compiled'] and r['binding_abi_passed'] for r in report['jobs']
    )
    write_json(destination / 'assessment.json', report)
    return {'directory': str(destination), 'report': report, 'inputs': str(receipt)}


def stage_overrides(batches, destination, *, skip_identical=True):
    """Build one cook override package from completed native compilation batches.

    `batches` lists (inputs_dir, results_dir) pairs: the snapshot written by a batch
    (plan.json, job captures and candidates) and its native results. A job becomes an
    override only when both programs compiled, the resource bindings are identical and the
    candidate file still matches its compiled hash. Natively identical programs are skipped
    (nothing to substitute). Rows carry no validation evidence ('validation_only').
    """
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new override package directory')
    rows, skipped = [], []
    for inputs, results in batches:
        inputs, results = Path(inputs).resolve(), Path(results).resolve()
        for job in load_plan(inputs / 'plan.json')['jobs']:
            folder = results / job['id']
            original = json.loads((folder / 'original/compilation.json').read_text(encoding='utf-8-sig'))
            candidate = json.loads((folder / 'candidate/compilation.json').read_text(encoding='utf-8-sig'))
            capture = load_capture(Path(job['capture']))
            reason = None
            if not (original.get('compiled') and candidate.get('compiled')):
                reason = 'not compiled'
            elif original.get('bindings') != candidate.get('bindings'):
                reason = 'resource binding ABI changed'
            elif (
                candidate.get('candidate_sha256') != digest(Path(job['candidate']))
                or candidate.get('context_id') != capture['context_id']
            ):
                raise ValueError('Native batch result no longer matches its candidate/capture: ' + job['id'])
            elif skip_identical and original.get('artifact_sha256') == candidate.get('artifact_sha256'):
                reason = 'native program identical to the original'
            if reason:
                skipped.append({'context_id': capture['context_id'], 'job': job['id'], 'reason': reason})
                continue
            name = f"sources/{capture['context_id']}.hlsl"
            target = confined(destination, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(job['candidate'], target)
            rows.append(
                {
                    'context_id': capture['context_id'],
                    'engine_version': capture['engine_version'],
                    'original_sha256': capture['files'][capture['source']],
                    'candidate_sha256': digest(target),
                    'source': name,
                    'state': 'validation_only',
                    'selection': capture['selection'],
                    'compiler_context': capture.get('compiler_context', {}),
                    'native_output_hash': candidate.get('output_hash'),
                }
            )
    if not 1 <= len(rows) <= 256:
        raise ValueError(f'An override package holds 1 to 256 contexts, got {len(rows)}')
    if len({r['context_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate override contexts across batches')
    write_json(destination / 'overrides.json', {'schemaVersion': 1, 'overrides': rows})
    write_json(
        destination / 'receipt.json',
        {
            'source': 'native_compile_batches',
            'contexts': len(rows),
            'skipped': skipped,
            'outputs_validated': False,
            'benchmarked': False,
            'requires_engine_hooks': True,
            'cook_tested': False,
            'installed': False,
        },
    )
    index = {p.relative_to(destination).as_posix(): digest(p) for p in sorted(destination.rglob('*')) if p.is_file()}
    write_json(destination / 'checksums.json', index)
    return {'directory': str(destination), 'overrides': len(rows), 'skipped': skipped}
