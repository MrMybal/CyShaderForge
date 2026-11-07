"""Isolated project cook and compile-hook audit, independent of any shader family."""

import json
from pathlib import Path
import re
import subprocess
from .project import confined, digest, write_json
from .unreal_worker import engine_command


def validate_request(request):
    if request.get('target_platform', 'Windows') not in ('Windows', 'Android_ASTC'):
        raise ValueError('Unsupported audited cook target')
    maps = request.get('maps', [])
    if not isinstance(maps, list) or not 1 <= len(maps) <= 32 or len(set(maps)) != len(maps):
        raise ValueError('Choose 1 to 32 distinct saved map packages')
    if any(
        not isinstance(m, str) or not re.fullmatch(r'/(Game|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+', m) or '//' in m
        for m in maps
    ):
        raise ValueError('Cook maps must be absolute Unreal package names')
    filter = request.get('capture_filter', '')
    if not isinstance(filter, str) or len(filter) > 256 or any(c in filter for c in '\r\n\0"'):
        raise ValueError('Invalid compiler capture filter')
    contexts = request.get('required_contexts', [])
    if (
        not isinstance(contexts, list)
        or len(contexts) > 256
        or len(set(contexts)) != len(contexts)
        or any(not re.fullmatch('[a-f0-9]{64}', c) for c in contexts)
    ):
        raise ValueError('Invalid required cook context identities')
    return maps, filter, contexts


def summarize(destination, version, maps, required, *, target_platform='Windows'):
    destination = Path(destination)
    audit = destination / 'audit'
    session = json.loads((audit / 'session.json').read_text(encoding='utf-8-sig'))
    if session['engine_version'] != version or not session['cook'] or not session['engine_hooks_compiled']:
        raise ValueError('Cook audit requires the actual source-engine hook and exact engine build')
    applied = []
    for file in sorted(audit.glob('applied-*.json')):
        row = json.loads(file.read_text(encoding='utf-8-sig'))
        if (
            row['engine_version'] != version
            or not row['cook']
            or row['state'] not in ('validation_only', 'host_validated')
            or any(
                not re.fullmatch('[a-f0-9]{64}', row.get(k, ''))
                for k in ('context_id', 'original_sha256', 'candidate_sha256')
            )
        ):
            raise ValueError('Invalid cook substitution audit')
        applied.append(row)
    missing = sorted(set(required) - {r['context_id'] for r in applied})
    # Plugins built before override reporting leave these fields absent (None = unknown).
    status_file = audit / 'overrides-status.json'
    status = json.loads(status_file.read_text(encoding='utf-8-sig')) if status_file.is_file() else None
    rejected = session.get('rejected_overrides')
    unapplied = status['unapplied'] if status else None
    # The cook itself may succeed while a selected job was not compiled (DDC or unused permutation).
    # Preserve that distinction; a cached or absent substitution is never counted as exercised.
    captures = []
    from .unreal import load_capture

    capture_files = sorted((destination / 'captures').glob('*/capture.json'))
    if len(capture_files) > 4096:
        raise ValueError('Cook capture exceeds 4096 compiler jobs; narrow the filter')
    for file in capture_files:
        capture = load_capture(file.parent)
        if capture['engine_version'] != version:
            raise ValueError('Cook capture engine build differs')
        captures.append(
            {
                'directory': file.parent.relative_to(destination).as_posix(),
                'context_id': capture['context_id'],
                'selection': capture['selection'],
                'source_sha256': capture['files'][capture['source']],
            }
        )
    index = {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealCaptureIndex',
        'engine_version': version,
        'completed': True,
        'captures': [{'file': f.relative_to(destination).as_posix(), 'sha256': digest(f)} for f in capture_files],
        'errors': [],
        'outputs_validated': False,
        'benchmarked': False,
    }
    write_json(destination / 'index.json', index)
    cooked = []
    for file in sorted((destination / 'cooked').rglob('*')):
        if file.is_file():
            cooked.append(
                {'file': file.relative_to(destination).as_posix(), 'bytes': file.stat().st_size, 'sha256': digest(file)}
            )
    if not cooked:
        raise ValueError('Cook produced no project output files')
    result = {
        'schemaVersion': 1,
        'engine_version': version,
        'maps': maps,
        'target_platform': target_platform,
        'cook_completed': True,
        'required_contexts_exercised': not missing,
        'missing_contexts': missing,
        'applied_overrides': applied,
        'rejected_overrides': rejected,
        'unapplied_overrides': unapplied,
        'captures': captures,
        'capture_index': 'index.json',
        'cooked_files': cooked,
        'audit': session,
        'benchmarked': False,
        'runtime_validated': False,
        'gain_claim': None,
        'scope': f'Exact compile jobs observed during this {target_platform} cook. Cook completion does not establish packaged runtime equivalence or a game performance gain.',
    }
    write_json(destination / 'cook.json', result)
    write_json(
        destination / 'checksums.json',
        {
            f.relative_to(destination).as_posix(): digest(f)
            for f in sorted(destination.rglob('*'))
            if f.is_file() and f.name != 'checksums.json'
        },
    )
    return result


def execute(request):
    maps, filter, required = validate_request(request)
    engine = Path(request['engine']).resolve()
    host = Path(request['host_project']).resolve()
    executable = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    if not executable.is_file() or host.suffix != '.uproject' or not host.is_file():
        raise ValueError('A built Unreal editor and host project are required')
    destination = Path(request['destination']).resolve()
    if destination.exists():
        raise ValueError('Choose a new cook output directory')
    destination.mkdir(parents=True)
    version = json.loads((engine / 'Engine/Build/Build.version').read_text(encoding='utf-8-sig'))
    # CookCommandlet consumes OutputDir; CookOutputDir is the AutomationTool option.
    # Keep the platform component explicit so UAT can subsequently stage this output.
    target = request.get('target_platform', 'Windows')
    arguments = [
        '-run=Cook',
        '-TargetPlatform=' + target,
        '-Map=' + '+'.join(maps),
        '-OutputDir=' + str(destination / 'cooked' / target),
        '-CysfAuditDir=' + str(destination / 'audit'),
        '-CysfFreshShaderKey',
        '-unattended',
        '-nop4',
        '-nosplash',
        '-nocrashreports',
        '-UTF8Output',
        '-nullrhi',
        '-abslog=' + str(destination / 'cook.engine.log'),
    ]
    if filter:
        arguments += ['-CysfCaptureDir=' + str(destination / 'captures'), '-CysfShaderFilter=' + filter]
    result = subprocess.run(
        engine_command(executable, host, arguments),
        executable=str(executable),
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        cwd=host.parent,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if result.returncode:
        file = destination / 'cook.engine.log'
        tail = file.read_text(encoding='utf-8-sig', errors='replace')[-5000:] if file.is_file() else 'No engine log'
        raise ValueError(f'Unreal cook failed ({result.returncode}); {file}\n{tail}')
    # FEngineVersion::ToString includes the actual branch and compatibility suffix; the
    # native audit is authoritative rather than reconstructing that string from Build.version.
    session = json.loads((destination / 'audit/session.json').read_text(encoding='utf-8-sig'))
    major_minor = f"{version['MajorVersion']}.{version['MinorVersion']}.{version['PatchVersion']}-"
    if not session['engine_version'].startswith(major_minor):
        raise ValueError('Cook engine audit differs from Build.version')
    metadata = summarize(destination, session['engine_version'], maps, required, target_platform=target)
    return {'ok': True, 'directory': str(destination), 'log': str(destination / 'cook.engine.log'), 'result': metadata}
