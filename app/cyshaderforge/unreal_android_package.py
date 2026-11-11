"""Build the private Android qualification APK in the existing isolated UE worker."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .project import ROOT, confined, digest, write_json
from .unreal_android import inspect_apk


def ps_literal(value):
    text = str(value)
    if any(c in text for c in ('\0', '\r', '\n')):
        raise ValueError('Invalid build argument')
    return "'" + text.replace("'", "''") + "'"


def execute(request):
    engine = Path(request['engine_root']).resolve()
    host = Path(request['host_project']).resolve()
    destination = Path(request['destination']).resolve()
    if destination.exists():
        raise ValueError('Choose a new APK package destination')
    if not (engine / 'Engine/Build/Build.version').is_file() or host.suffix != '.uproject' or not host.is_file():
        raise ValueError('A built Unreal engine and private host are required')
    maps = request.get('maps', ['/Game/CysfScene/Scene'])
    if (
        not 1 <= len(maps) <= 32
        or len(set(maps)) != len(maps)
        or any(not re.fullmatch(r'/(Game|Engine|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+', m) for m in maps)
    ):
        raise ValueError('Choose one to 32 explicit Unreal map packages')
    shell = shutil.which('pwsh') or shutil.which('powershell')
    if not shell:
        raise ValueError('PowerShell is required for Unreal Android packaging')
    script = ROOT / 'integrations/unreal/build_android.ps1'
    command = (
        '& '
        + ps_literal(script)
        + ' -Engine '
        + ps_literal(engine)
        + ' -HostProject '
        + ps_literal(host)
        + ' -Destination '
        + ps_literal(destination)
        + ' -Python '
        + ps_literal(sys.executable)
    )
    command += ' -Maps @(' + ','.join(ps_literal(m) for m in maps) + ')'
    if request.get('skip_build', False):
        command += ' -SkipBuild'
    # Paths/map values are single-quoted PowerShell literals, never interpolated code.
    result = subprocess.run(
        [shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', command],
        capture_output=True,
        text=True,
        encoding='utf8',
        errors='replace',
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    log = destination / 'packaging.log'
    if destination.is_dir():
        log.write_text(result.stdout + result.stderr, encoding='utf8')
    if result.returncode:
        raise ValueError('Android packaging failed; inspect ' + str(log))
    receipt = json.loads((destination / 'package.json').read_text(encoding='utf-8-sig'))
    audit_file = confined(destination, receipt['cook_audit'])
    if digest(audit_file) != receipt['cook_audit_sha256']:
        raise ValueError('Packaged cook audit hash changed')
    identity = inspect_apk(receipt['apk'])
    if identity['apk_sha256'] != receipt['apk_sha256']:
        raise ValueError('Packaged APK hash changed')
    receipt['apk_identity'] = identity
    write_json(destination / 'package.json', receipt)
    return {'ok': True, 'directory': str(destination), 'result': receipt, 'log': str(log)}
