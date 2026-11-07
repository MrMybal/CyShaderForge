"""Bounded opt-in cooked runtime harness; independently verify its raw GPU readbacks."""

import json
from pathlib import Path
import re
import struct
import subprocess
from .project import confined, digest, write_json
from .unreal_worker import unreal_command

COUNTS = (0, 1, 63, 64, 65, 257, 4097)


def verify(root, *, require_cooked=True, expected_output_hash=''):
    root = Path(root)
    report = json.loads((root / 'runtime.json').read_text(encoding='utf-8-sig'))
    if (
        report.get('schemaVersion') != 1
        or report.get('shader_type') != 'FCysfRuntimeProbeCS'
        or not report.get('real_rhi')
    ):
        raise ValueError('Expected the actual Runtime Qualification Harness GPU receipt')
    if require_cooked and not report.get('requires_cooked_data'):
        raise ValueError('This receipt was not produced by a cooked runtime')
    if report.get('backend') not in ('D3D12', 'Vulkan') or not report.get('gpu') or not report.get('driver_version'):
        raise ValueError('Runtime hardware/backend/driver identity is incomplete')
    from .unreal_scene import valid_shader_hash

    if not valid_shader_hash(report.get('output_hash'), report.get('engine_version', '')):
        raise ValueError('Invalid runtime shader identity')
    if expected_output_hash and report['output_hash'].lower() != expected_output_hash.lower():
        raise ValueError('Cooked runtime executed a different shader than the selected compiler output')
    cases = report.get('cases', [])
    if (
        len(cases) != len(COUNTS)
        or {c['count'] for c in cases} != set(COUNTS)
        or len({c['file'].lower() for c in cases}) != len(cases)
    ):
        raise ValueError('Runtime readback coverage is incomplete or ambiguous')
    checked = []
    for case in cases:
        count = case['count']
        file = confined(root, case['file'])
        data = file.read_bytes()
        if case.get('guard_elements') != 64 or len(data) != (count + 64) * 4:
            raise ValueError('Runtime readback/guard size differs')
        values = struct.unpack('<' + 'I' * (count + 64), data)
        failed = sum(value != ((i * 17) ^ 0x5A5A if i < count else 0xCDCDCDCD) for i, value in enumerate(values))
        if case['passed'] != (failed == 0):
            raise ValueError('Runtime verdict differs from the independent CPU oracle')
        checked.append({**case, 'sha256': digest(file), 'failed_elements': failed})
    passed = all(c['failed_elements'] == 0 for c in checked)
    if report['passed'] != passed or report.get('benchmarked') is not False:
        raise ValueError('Runtime summary differs from its readbacks')
    return {
        **report,
        'cases': checked,
        'independently_verified': True,
        'gain_claim': None,
        'scope': 'Controlled cooked Global Shader and guard outputs only; no whole-game behavior or performance claim',
    }


def execute(request):
    executable = Path(request['game_executable']).resolve()
    if executable.suffix.lower() != '.exe' or not executable.is_file():
        raise ValueError('Choose the built Unreal game executable')
    host = Path(request['project']).resolve() if request.get('project') else None
    if host and (host.suffix != '.uproject' or not host.is_file()):
        raise ValueError('Optional loose-runtime project must be a .uproject')
    backend = request.get('backend', 'd3d12')
    adapter = request.get('adapter', 0)
    if backend not in ('d3d12', 'vulkan') or not isinstance(adapter, int) or not 0 <= adapter <= 32:
        raise ValueError('Invalid runtime backend or adapter')
    destination = Path(request['destination']).resolve()
    if destination.exists():
        raise ValueError('Choose a new runtime proof directory')
    destination.mkdir(parents=True)
    log = destination / 'runtime.engine.log'
    arguments = [
        '-CysfRuntimeReport=' + str(destination / 'readbacks'),
        '-' + backend,
        '-sm6',
        '-graphicsadapter=' + str(adapter),
        '-unattended',
        '-nosplash',
        '-nocrashreports',
        '-nullsound',
        '-windowed',
        '-ResX=64',
        '-ResY=64',
        '-abslog=' + str(log),
    ]
    result = subprocess.run(
        unreal_command(executable, arguments, host),
        executable=str(executable),
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        cwd=executable.parent,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if result.returncode not in (0, 1) or not (destination / 'readbacks/runtime.json').is_file():
        tail = log.read_text(encoding='utf-8-sig', errors='replace')[-4000:] if log.exists() else 'No runtime log'
        raise ValueError(f'Unreal runtime probe failed ({result.returncode}); {log}\n{tail}')
    checked = verify(
        destination / 'readbacks',
        require_cooked=request.get('require_cooked', True),
        expected_output_hash=request.get('expected_output_hash', ''),
    )
    checked.update(executable_sha256=digest(executable), requested_adapter=adapter)
    if checked['backend'] != ('D3D12' if backend == 'd3d12' else 'Vulkan'):
        raise ValueError('Runtime selected a different RHI')
    write_json(destination / 'runtime-proof.json', checked)
    write_json(
        destination / 'checksums.json',
        {f.relative_to(destination).as_posix(): digest(f) for f in sorted(destination.rglob('*')) if f.is_file()},
    )
    return {'ok': True, 'directory': str(destination), 'result': checked, 'log': str(log)}
