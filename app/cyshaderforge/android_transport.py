"""Bounded ADB transport for the isolated Android Vulkan executable; no shell user commands."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid

from cytools_core import CyToolError
from .project import ROOT, digest, write_json

RUN = re.compile(r'/data/local/tmp/cysf-run-[a-f0-9]{32}')
PROPERTIES = (
    'ro.product.model',
    'ro.build.version.release',
    'ro.build.version.sdk',
    'ro.product.cpu.abi',
    'ro.build.fingerprint',
    'ro.soc.manufacturer',
    'ro.soc.model',
)


def adb_path():
    selected = os.getenv('CYSF_ADB') or shutil.which('adb')
    if not selected:
        sdk = os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT')
        if not sdk and os.name == 'nt':
            sdk = str(Path(os.environ.get('LOCALAPPDATA', '')) / 'Android/Sdk')
        selected = str(Path(sdk) / 'platform-tools' / ('adb.exe' if os.name == 'nt' else 'adb')) if sdk else ''
    if not selected or not Path(selected).is_file():
        raise CyToolError('MissingDependency', 'Android platform-tools adb is required; set CYSF_ADB')
    return Path(selected).resolve()


def runner_path():
    file = Path(os.getenv('CYSF_ANDROID_WORKER', ROOT / 'runtime/android-arm64/cysf-vulkan-worker')).resolve()
    if not file.is_file():
        raise CyToolError('MissingDependency', 'Build the Android ARM64 runner with app/scripts/build-android.ps1')
    with file.open('rb') as stream:
        header = stream.read(20)
    if header[:4] != b'\x7fELF':
        raise ValueError('The Android runner must be an ELF executable')
    if len(header) < 20 or header[4] != 2 or int.from_bytes(header[18:20], 'little') != 183:
        raise ValueError('The Android runner must be an ARM64 ELF executable')
    return file


class Adb:
    def __init__(self, serial='', executable=None):
        self.executable = Path(executable) if executable else adb_path()
        if not serial:
            result = self.command(['devices'], selected=False)
            states = [
                line.split()
                for line in result.stdout.splitlines()
                if len(line.split()) == 2 and not line.startswith('List of devices')
            ]
            ready = [row[0] for row in states if row[1] == 'device']
            if len(ready) != 1:
                raise CyToolError(
                    'DeviceSelection', 'Connect/authorize one Android device, or select it with --android-device'
                )
            serial = ready[0]
        if not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', serial):
            raise ValueError('Invalid ADB device selector')
        self.serial = serial

    def command(self, args, *, timeout=20, selected=True, check=True):
        # Windows platform-tools can reject >MAX_PATH even when Python supports it.
        if os.name == 'nt' and args and args[0] in ('push', 'pull', 'install'):
            index = 2 if args[0] == 'pull' else (len(args) - 1 if args[0] == 'install' else 1)
            local = Path(args[index]).resolve()
            if len(str(local)) >= 240:
                with tempfile.TemporaryDirectory(prefix='cysf-adb-') as temporary:
                    short = Path(temporary) / 'payload'
                    adjusted = list(args)
                    adjusted[index] = str(short)
                    if len(str(short)) >= 240:
                        raise CyToolError('MissingDependency', 'ADB requires a shorter Windows TEMP directory')
                    if args[0] in ('push', 'install'):
                        shutil.copyfile(local, short)
                    result = self.command(adjusted, timeout=timeout, selected=selected, check=check)
                    if args[0] == 'pull' and not result.returncode:
                        local.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(short, local)
                    return result
        command = [str(self.executable), *(['-s', self.serial] if selected else []), *map(str, args)]
        try:
            value = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=timeout,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except subprocess.TimeoutExpired as error:
            raise CyToolError('Timeout', 'ADB command exceeded its deadline') from error
        serial = getattr(self, 'serial', '')
        diagnostic = value.stderr.replace(serial, '[device]') if serial else value.stderr
        if check and value.returncode:
            raise CyToolError('DeviceError', 'ADB operation failed: ' + diagnostic[-1500:])
        return value

    def shell(self, script, **options):
        # adb shell joins argv on the remote shell. Quote the complete inner script.
        return self.command(['shell', 'sh', '-c', shlex.quote(script)], **options)

    def identity(self):
        script = 'for key in ' + ' '.join(PROPERTIES) + '; do printf \'%s\\n\' "$(getprop "$key")"; done'
        lines = self.shell(script).stdout.replace('\r', '').splitlines()
        if len(lines) != len(PROPERTIES):
            raise CyToolError('DeviceError', 'Incomplete Android device identity')
        value = dict(zip(PROPERTIES, lines, strict=True))
        if value['ro.product.cpu.abi'] != 'arm64-v8a':
            raise ValueError('The Android target must expose arm64-v8a')
        return {**value, 'adb_device_sha256': hashlib.sha256(self.serial.encode()).hexdigest()}

    def telemetry(self):
        result = self.shell(
            'dumpsys battery; printf "\\nCYSF_LEVELS\\n"; getprop debug.oculus.cpuLevel; getprop debug.oculus.gpuLevel; printf "\\nCYSF_THERMAL\\n"; dumpsys thermalservice',
            check=False,
            timeout=10,
        )
        raw = result.stdout.replace('\r', '')
        battery = {}
        for name in (
            'AC powered',
            'USB powered',
            'Wireless powered',
            'status',
            'level',
            'scale',
            'voltage',
            'temperature',
        ):
            match = re.search(r'^\s*' + re.escape(name) + r':\s*([^\r\n]+)', raw, re.M)
            if match:
                battery[name] = match[1].strip()
        status = re.search(r'Thermal Status:\s*(\d+)', raw)
        levels = raw.partition('CYSF_LEVELS\n')[2].partition('CYSF_THERMAL')[0].splitlines()
        return {
            'battery': battery,
            'battery_temperature_c': float(battery['temperature']) / 10
            if battery.get('temperature', '').lstrip('-').isdigit()
            else None,
            'thermal_status': int(status[1]) if status else None,
            'requested_cpu_level': levels[0].strip() if len(levels) > 0 else None,
            'requested_gpu_level': levels[1].strip() if len(levels) > 1 else None,
            'clock_policy': 'not modified; effective GPU clocks/power and XR compositor load are not controlled',
            'collected_unix_seconds': time.time(),
        }

    def deploy(self, runner):
        runner = Path(runner)
        sha = digest(runner)
        directory = '/data/local/tmp/cysf-worker-' + sha[:24]
        remote = directory + '/cysf-vulkan-worker'
        actual = self.shell('sha256sum ' + remote, check=False).stdout.split()
        if actual and actual[0] == sha:
            return remote
        self.shell('mkdir -p ' + directory)
        temporary = directory + '/upload-' + uuid.uuid4().hex
        self.command(['push', str(runner), temporary], timeout=60)
        self.shell('chmod 700 ' + temporary + ' && mv -f ' + temporary + ' ' + remote)
        actual = self.shell('sha256sum ' + remote).stdout.split()
        if not actual or actual[0] != sha:
            raise CyToolError('DeviceError', 'Deployed Android worker hash differs')
        return remote

    def cancel(self, root):
        if not RUN.fullmatch(root):
            raise ValueError('Refusing a non-owned Android run path')
        script = f'pid=$(cat {root}/run.pid 2>/dev/null); case "$pid" in ""|*[!0-9]*) exit 0;; esac; '
        script += f'case "$(tr \'\\000\' \' \' < /proc/$pid/cmdline 2>/dev/null)" in *{root}*) kill -9 "$pid" 2>/dev/null;; esac'
        self.shell(script, timeout=3, check=False)

    def cleanup(self, root):
        if not RUN.fullmatch(root):
            raise ValueError('Refusing a non-owned Android cleanup path')
        self.shell('rm -rf -- ' + root, timeout=5, check=False)

    LEVEL_PROPERTIES = (('cpu', 'debug.oculus.cpuLevel'), ('gpu', 'debug.oculus.gpuLevel'))

    def set_levels(self, levels):
        """Request Quest CPU/GPU levels; return the previous values for restore_levels."""
        if set(levels) != {'cpu', 'gpu'} or any(type(levels[k]) is not int or not 0 <= levels[k] <= 5 for k in levels):
            raise ValueError('Performance levels must be integers 0..5 for cpu and gpu')
        previous = {
            name: self.shell('getprop ' + prop, check=False).stdout.strip() for name, prop in self.LEVEL_PROPERTIES
        }
        for name, prop in self.LEVEL_PROPERTIES:
            self.shell(f'setprop {prop} {levels[name]}')
        applied = {
            name: self.shell('getprop ' + prop, check=False).stdout.strip() for name, prop in self.LEVEL_PROPERTIES
        }
        if applied != {k: str(v) for k, v in levels.items()}:
            self.restore_levels(previous)
            raise CyToolError('DeviceError', 'The device refused the requested performance levels')
        return previous

    def restore_levels(self, previous):
        for name, prop in self.LEVEL_PROPERTIES:
            value = previous.get(name, '')
            if value and not value.isdigit():
                raise ValueError('Unexpected previous performance level')
            self.shell(f'setprop {prop} ' + (value or '""'), check=False)
        return {name: self.shell('getprop ' + prop, check=False).stdout.strip() for name, prop in self.LEVEL_PROPERTIES}

    def invoke(self, runner, root, local, parameters=None, *, timeout=50, telemetry=True, levels=None):
        if not RUN.fullmatch(root):
            raise ValueError('Invalid Android run path')
        local = Path(local)
        local.mkdir(parents=True, exist_ok=True)
        remote = self.deploy(runner)
        self.shell('mkdir -p ' + root)
        uploads = 0
        pulls = {}
        request = json.loads(json.dumps(parameters)) if parameters is not None else None
        previous_levels = None
        restored_levels = None
        try:
            if levels:
                previous_levels = self.set_levels(levels)
            telemetry_before = self.telemetry() if telemetry else None
            started = time.monotonic()
            if request is not None:
                with tempfile.TemporaryDirectory(prefix='cysf-upload-') as staging:
                    payload = Path(staging) / 'payload'
                    payload.mkdir()
                    counter = 0

                    def translate(value):
                        nonlocal counter, uploads
                        if isinstance(value, list):
                            return [translate(item) for item in value]
                        if not isinstance(value, dict):
                            return value
                        result = {}
                        for key, item in value.items():
                            if key in ('spirv', 'artifact', 'input', 'index_input') and isinstance(item, str):
                                source = Path(item).resolve()
                                if not source.is_file() or source.stat().st_size > 512 * 1024**2:
                                    raise ValueError('Invalid Android shader/input file')
                                filename = 'input-' + str(counter)
                                counter += 1
                                remote_file = root + '/payload/' + filename
                                shutil.copyfile(source, payload / filename)
                                uploads += source.stat().st_size
                                result[key] = remote_file
                            elif key in ('output', 'depth_output_path', 'stencil_output_path') and isinstance(
                                item, str
                            ):
                                remote_file = root + '/output-' + str(counter)
                                counter += 1
                                pulls[remote_file] = Path(item).resolve()
                                result[key] = remote_file
                            else:
                                result[key] = translate(item)
                        return result

                    request = translate(request)
                    self.command(['push', str(payload), root + '/'], timeout=60)
                    write_json(local / 'request.json', {'parameters': request})
                    self.command(['push', str(local / 'request.json'), root + '/request.json'])
            upload_wall_ms = 1000 * (time.monotonic() - started)
            arguments = '--probe' if request is None else '--request ' + root + '/request.json'
            script = f'echo $$ > {root}/run.pid; exec {remote} {arguments}'
            command = (
                'timeout -s KILL '
                + str(max(1, int(timeout)))
                + ' sh -c '
                + shlex.quote(script)
                + f' > {root}/response.json 2> {root}/stderr.txt'
            )
            execution_start = time.monotonic()
            result = self.shell(command, timeout=timeout + 5, check=False)
            execution_wall_ms = 1000 * (time.monotonic() - execution_start)
            self.command(['pull', root + '/response.json', str(local / 'response.json')])
            self.command(['pull', root + '/stderr.txt', str(local / 'stderr.txt')], check=False)
            if result.returncode in (124, 137):
                raise CyToolError('Timeout', 'Android runner exceeded its device-side deadline')
            if result.returncode:
                raise CyToolError(
                    'DeviceError', f'Android runner exited with {result.returncode}; inspect retained device stderr'
                )
            response = json.loads((local / 'response.json').read_text(encoding='utf-8-sig'))
            if response.get('ok') and request is not None:
                pull_start = time.monotonic()
                outputs = {}
                for name, file in response['outputs'].items():
                    if file not in pulls:
                        raise ValueError('Android worker returned an undeclared output path')
                    target = pulls[file]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self.command(['pull', file, str(target)], timeout=60)
                    outputs[name] = str(target)
                response['outputs'] = outputs
                response['transport'] = {
                    'target': 'android_adb',
                    'upload_wall_ms': upload_wall_ms,
                    'execution_wall_ms': execution_wall_ms,
                    'pull_wall_ms': 1000 * (time.monotonic() - pull_start),
                    'uploaded_bytes': uploads,
                    'scope': 'ADB and process wall times excluded from Vulkan GPU timestamps',
                }
            if telemetry:
                response['execution_conditions'] = {
                    'before': telemetry_before,
                    'after': self.telemetry(),
                    'scope': 'Headless Vulkan under the ADB shell; not an Unreal scene or XR frame measurement',
                }
            if levels:
                restored_levels = self.restore_levels(previous_levels)
                previous_levels = None
                response.setdefault('execution_conditions', {})['performance_levels'] = {
                    'requested': levels,
                    'restored_to': restored_levels,
                    'scope': 'debug.oculus.cpuLevel/gpuLevel requested for this timed run only; effective clocks are not read back',
                }
            write_json(local / 'android-response.json', response)
            return response
        finally:
            if previous_levels is not None:
                try:
                    self.restore_levels(previous_levels)
                except CyToolError:
                    pass
            # Device disconnection must not hide the initial compiler/execution error.
            for operation in (self.cancel, self.cleanup):
                try:
                    operation(root)
                except CyToolError:
                    pass
