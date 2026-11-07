"""Hash-checked project configuration overlays and guarded rollback; never edit an engine."""

from pathlib import Path
from contextlib import closing
import copy
import json
import os
import re
import uuid
from cytools_core.storage import RuntimeLock
from .history import utc
from .project import confined, digest, write_json


def package(root):
    root = Path(root).resolve()
    checks = json.loads((root / 'checksums.json').read_text(encoding='utf-8-sig'))
    if not isinstance(checks, dict) or not 2 <= len(checks) <= 4096:
        raise ValueError('Invalid override package checksum index')
    total = 0
    if len({n.lower() for n in checks}) != len(checks):
        raise ValueError('Ambiguous override package paths')
    for name, sha in checks.items():
        file = confined(root, name)
        total += file.stat().st_size
        if total > 2 * 1024**3 or digest(file) != sha:
            raise ValueError('Override package content changed or exceeds 2 GiB')
    manifest = json.loads((root / 'overrides.json').read_text(encoding='utf-8-sig'))
    if manifest.get('schemaVersion') != 1 or not 1 <= len(manifest.get('overrides', [])) <= 256:
        raise ValueError('Invalid override manifest')
    if 'overrides.json' not in checks or 'receipt.json' not in checks:
        raise ValueError('Override manifest/receipt is not indexed')
    if len({r['context_id'] for r in manifest['overrides']}) != len(manifest['overrides']):
        raise ValueError('Duplicate override contexts')
    for row in manifest['overrides']:
        if any(
            not re.fullmatch('[a-f0-9]{64}', row.get(k, ''))
            for k in ('context_id', 'candidate_sha256', 'original_sha256')
        ):
            raise ValueError('Invalid override context/source identity')
        if (
            row['state'] not in ('validation_only', 'host_validated')
            or checks.get(row['source']) != row['candidate_sha256']
        ):
            raise ValueError('Override source/state differs from its index')
        if row['state'] == 'host_validated' and not row.get('validation'):
            raise ValueError('Cook-eligible override lacks scene evidence')
        if row['state'] == 'host_validated':
            from .unreal_scene import load, check

            proof = confined(root, row['validation']['root'])
            if digest(proof / 'checksums.json') != row['validation']['checksums_sha256']:
                raise ValueError('Scene evidence index changed')
            evidence = json.loads((proof / 'checksums.json').read_text())
            for name, sha in evidence.items():
                if digest(confined(proof, name)) != sha:
                    raise ValueError('Scene evidence changed')
                relative = confined(proof, name).relative_to(root).as_posix()
                if checks.get(relative) != sha:
                    raise ValueError('Scene evidence is not indexed in the override package')
            request = json.loads((proof / 'request.json').read_text())
            if row['validation'].get('workload_id') in ('controlled_global_v1', 'controlled_runtime_global_v1'):
                from .unreal_cook_proof import verify

                assessment = verify(proof)
                engine_version = request['engine_version']
            else:
                scene = load(proof / 'scene/scene.json')
                receipt = json.loads((proof / 'scene-readbacks.json').read_text())
                assessment = check(proof, receipt, scene, digest(proof / 'request.json'))
                engine_version = scene['engine_version']
            if not assessment['passed'] or assessment != json.loads((proof / 'assessment.json').read_text()):
                raise ValueError('Override scene evidence did not pass')
            if (
                request['context_id'] != row['context_id']
                or request['candidate']['source_sha256'] != row['candidate_sha256']
                or request['baseline']['source_sha256'] != row['original_sha256']
                or engine_version != row['engine_version']
            ):
                raise ValueError('Override differs from validated source/context/engine')
    return manifest, checks


def _atomic(file, data):
    temp = file.with_name(file.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_bytes(data)
    os.replace(temp, file)


def install(source, project, engine_version):
    source = Path(source).resolve()
    project = Path(project).resolve()
    if project.suffix != '.uproject' or not project.is_file():
        raise ValueError('Expected a compiled Unreal host project')
    manifest, checks = package(source)
    if any(r['engine_version'] != engine_version for r in manifest['overrides']):
        raise ValueError('Override package requires the exact engine build')
    if any(r['state'] != 'host_validated' for r in manifest['overrides']):
        raise ValueError(
            'Project installation requires scene-validated overrides; validation-only previews stay outside active config'
        )
    config = confined(project.parent, 'Config/CyShaderForge')
    config.mkdir(parents=True, exist_ok=True)
    with closing(RuntimeLock(config / 'override-install.lock.sqlite3')):
        current = confined(config, 'overrides.json')
        before = current.read_bytes() if current.exists() else None
        previous = json.loads(before) if before else {'schemaVersion': 1, 'overrides': []}
        if previous.get('schemaVersion') != 1 or not isinstance(previous.get('overrides'), list):
            raise ValueError('Existing project override manifest is invalid')
        identifier = uuid.uuid4().hex
        proof_root = confined(project.parent, 'Saved/CyShaderForge/OverrideTransactions/' + identifier)
        proof_root.mkdir(parents=True)
        if before is not None:
            (proof_root / 'before.json').write_bytes(before)
        package_id = digest(source / 'checksums.json')
        relative = 'packages/' + package_id
        target = confined(config, relative)
        target.mkdir(parents=True, exist_ok=True)
        for name, sha in checks.items():
            output = confined(target, name)
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.exists() and digest(output) != sha:
                raise ValueError('Previously installed immutable package changed')
            if not output.exists():
                _atomic(output, confined(source, name).read_bytes())
            if digest(output) != sha:
                raise ValueError('Installed package hash mismatch')
        rows = copy.deepcopy(manifest['overrides'])
        for row in rows:
            row['source'] = relative + '/' + row['source']
            row['validation']['root'] = relative + '/' + row['validation']['root']
            row['installation_transaction'] = identifier
        replaced = {r['context_id'] for r in rows}
        merged = {
            'schemaVersion': 1,
            'overrides': [r for r in previous['overrides'] if r['context_id'] not in replaced] + rows,
        }
        data = (json.dumps(merged, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode('utf8')
        import hashlib

        receipt = {
            'schemaVersion': 1,
            'transaction': identifier,
            'created': utc(),
            'project': str(project),
            'package_sha256': package_id,
            'before_sha256': digest(proof_root / 'before.json') if before is not None else None,
            'installed_sha256': hashlib.sha256(data).hexdigest(),
            'contexts': sorted(replaced),
            'cook_tested': False,
            'engine_modified': False,
        }
        write_json(proof_root / 'receipt.json', receipt)
        _atomic(current, data)
        write_json(proof_root / 'applied.json', {'sha256': digest(current), 'created': utc()})
    return {
        'transaction': identifier,
        'directory': str(proof_root),
        'manifest': str(current),
        'installed': True,
        'cook_tested': False,
    }


def rollback(project, transaction):
    import re

    project = Path(project).resolve()
    if not re.fullmatch('[a-f0-9]{32}', transaction):
        raise ValueError('Invalid override transaction id')
    config = confined(project.parent, 'Config/CyShaderForge')
    proof_root = confined(project.parent, 'Saved/CyShaderForge/OverrideTransactions/' + transaction)
    receipt = json.loads((proof_root / 'receipt.json').read_text())
    applied = json.loads((proof_root / 'applied.json').read_text())
    if receipt['project'] != str(project) or (proof_root / 'rollback.json').exists():
        raise ValueError('Transaction belongs to another project or was already rolled back')
    with closing(RuntimeLock(config / 'override-install.lock.sqlite3')):
        current = confined(config, 'overrides.json')
        if applied['sha256'] != receipt['installed_sha256'] or digest(current) != receipt['installed_sha256']:
            raise ValueError('Project manifest changed after installation; rollback would overwrite later edits')
        if receipt['before_sha256'] is None:
            current.unlink()
        else:
            before = proof_root / 'before.json'
            if digest(before) != receipt['before_sha256']:
                raise ValueError('Override rollback backup changed')
            _atomic(current, before.read_bytes())
        write_json(
            proof_root / 'rollback.json',
            {'created': utc(), 'restored_sha256': receipt['before_sha256'], 'packages_retained': True},
        )
    return {'transaction': transaction, 'restored': True, 'packages_retained': True}
