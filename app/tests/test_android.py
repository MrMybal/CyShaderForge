"""Android transport contracts; synthetic responses do not qualify a device."""

import json
from pathlib import Path
import subprocess
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.android_transport import Adb, RUN, runner_path
from cyshaderforge.backend import create_backend

ROOT = '/data/local/tmp/cysf-run-' + '1' * 32


def test_owned_remote_path_guards():
    adb = object.__new__(Adb)
    for path in ('/data/local/tmp', '/', '/data/local/tmp/cysf-run-' + '1' * 32 + ';id', ROOT + '/../other'):
        with pytest.raises(ValueError):
            adb.cancel(path)
        with pytest.raises(ValueError):
            adb.cleanup(path)
    assert RUN.fullmatch(ROOT)


def test_cancel_checks_pid_and_exact_unique_job_context():
    adb = object.__new__(Adb)
    scripts = []
    adb.shell = lambda script, **kw: scripts.append(script)
    adb.cancel(ROOT)
    assert '/proc/$pid/cmdline' in scripts[0] and ROOT in scripts[0] and 'kill -9 "$pid"' in scripts[0]
    assert '*[!0-9]*' in scripts[0]


def test_shell_quotes_the_complete_remote_script():
    adb = object.__new__(Adb)
    calls = []
    adb.command = lambda args, **kw: calls.append(args)
    adb.shell("printf '%s' 'a b'; echo done")
    import shlex

    assert calls == [['shell', 'sh', '-c', shlex.quote("printf '%s' 'a b'; echo done")]]


def test_telemetry_preserves_empty_cpu_level():
    adb = object.__new__(Adb)
    adb.shell = lambda *a, **k: subprocess.CompletedProcess(
        [], 0, '  level: 75\n  temperature: 321\nCYSF_LEVELS\n\n3\n\nCYSF_THERMAL\nThermal Status: 0\n', ''
    )
    value = adb.telemetry()
    assert value['requested_cpu_level'] == '' and value['requested_gpu_level'] == '3'
    assert value['battery_temperature_c'] == 32.1 and value['thermal_status'] == 0


def test_selection_never_falls_back_or_accepts_shell_syntax(monkeypatch, tmp_path):
    def devices(*a, **k):
        return subprocess.CompletedProcess([], 0, 'List of devices attached\na device\nb device\n', '')

    monkeypatch.setattr(Adb, 'command', devices)
    with pytest.raises(CyToolError, match='one Android'):
        Adb(executable=tmp_path / 'adb')
    with pytest.raises(ValueError):
        Adb('device; command', tmp_path / 'adb')
    with pytest.raises(CyToolError, match='requires'):
        create_backend('d3d12', execution_target='android')


def test_arm64_header_validation(monkeypatch, tmp_path):
    file = tmp_path / 'runner'
    monkeypatch.setenv('CYSF_ANDROID_WORKER', str(file))
    file.write_bytes(b'MZ' + bytes(30))
    with pytest.raises(ValueError, match='ELF'):
        runner_path()
    file.write_bytes(b'\x7fELF\x02' + bytes(13) + b'\xb7\x00')
    assert runner_path() == file


@pytest.mark.parametrize('operation', ['push', 'pull'])
def test_windows_long_transfer_paths_use_short_staging(monkeypatch, tmp_path, operation):
    import os

    if os.name != 'nt':
        pytest.skip('Windows platform-tools path constraint')
    local = tmp_path / ('nested-' + 'a' * 75) / ('nested-' + 'b' * 75) / 'payload.bin'
    local.parent.mkdir(parents=True)
    if operation == 'push':
        local.write_bytes(b'payload')
    calls = []

    def run(command, **options):
        args = command[3:]
        calls.append(args)
        short = Path(args[1] if operation == 'push' else args[2])
        assert len(str(short)) < 240
        if operation == 'push':
            assert short.read_bytes() == b'payload'
        else:
            short.write_bytes(b'readback')
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(subprocess, 'run', run)
    adb = Adb('unit-device', tmp_path / 'adb')
    args = ['push', str(local), ROOT + '/input'] if operation == 'push' else ['pull', ROOT + '/output', str(local)]
    adb.command(args)
    if operation == 'pull':
        assert local.read_bytes() == b'readback'
    assert len(calls) == 1


def test_target_and_device_are_distinct_runtime_cache_entries(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    from cyshaderforge.process_worker import ProcessWorker
    from cyshaderforge import tool
    from test_runtime import wait

    calls = []

    def factory(backend, **options):
        calls.append(options)
        worker = lambda: ProcessWorker([sys.executable, '-c', 'pass'])
        return SimpleNamespace(gpu=worker(), compiler=worker(), probe=lambda: [{'name': options['execution_target']}])

    monkeypatch.setattr(tool, 'create_backend', factory)
    with tool.create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('target cache test')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        for target, device in [
            ('desktop', ''),
            ('android', 'fixture-a'),
            ('android', 'fixture-b'),
            ('android', 'fixture-a'),
        ]:
            job = wait(
                runtime,
                actor,
                runtime.submit(
                    actor,
                    session,
                    'devices',
                    {'backend': 'vulkan', 'execution_target': target, 'android_device': device},
                ),
            )
            assert job['state'] == 'Completed', job.get('error')
            assert job['outputs']['adapters'][0]['name'] == target
    assert len(calls) == 3


def test_android_capabilities_follow_device_features_without_emulation():
    from cyshaderforge.android_backend import AndroidVulkanBackend

    backend = object.__new__(AndroidVulkanBackend)
    backend.device_identity = {'ro.product.model': 'fixture'}
    value = backend.capabilities(
        {'graphics_features': {'pixel': True, 'mesh': True}, 'ray_tracing': {'ray_pipeline': True, 'ray_query': True}}
    )
    stages = {row['stage']: row for row in value['stages']}
    assert stages['pixel']['execution'] and stages['mesh']['execution']
    assert not stages['geometry']['execution'] and not stages['amplification']['execution']
    assert value['ray_query']['execution'] and value['ray_pipeline']['execution']
    assert value['execution_target']['kind'] == 'android_adb'


class FakeAdb(Adb):
    def __init__(self):
        self.files = {}
        self.scripts = []
        self.transfers = []
        self.code = 0
        self.forge = False

    def deploy(self, runner):
        return '/data/local/tmp/cysf-worker-123/worker'

    def telemetry(self):
        return {'thermal_status': 0}

    def shell(self, script, **kw):
        self.scripts.append(script)
        if script.startswith('timeout '):
            parameters = json.loads(self.files[ROOT + '/request.json'])['parameters']
            output = parameters['resources'][0]['output']
            self.files[output] = b'readback'
            self.files[ROOT + '/response.json'] = json.dumps(
                {'ok': True, 'outputs': {'Out': '/undeclared' if self.forge else output}}
            ).encode()
            self.files[ROOT + '/stderr.txt'] = b''
        return subprocess.CompletedProcess([], self.code if script.startswith('timeout ') else 0, '', '')

    def command(self, args, **kw):
        self.transfers.append(args)
        if args[0] == 'push':
            source = Path(args[1])
            if source.is_dir():
                for file in source.iterdir():
                    self.files[args[2].rstrip('/') + '/' + source.name + '/' + file.name] = file.read_bytes()
            else:
                self.files[args[2]] = source.read_bytes()
        elif args[0] == 'pull':
            Path(args[2]).write_bytes(self.files[args[1]])
        return subprocess.CompletedProcess([], 0, '', '')


def test_transport_rewrites_linked_artifacts_and_collects_only_declared_outputs(tmp_path):
    adb = FakeAdb()
    artifact = tmp_path / 'shader.spv'
    artifact.write_bytes(b'spirv')
    out = tmp_path / 'out.bin'
    parameters = {
        'spirv': str(artifact),
        'pipeline': {'stages': {'next': {'artifact': str(artifact)}}},
        'resources': [{'input': str(artifact), 'output': str(out)}],
    }
    result = adb.invoke(artifact, ROOT, tmp_path / 'logs', parameters, timeout=17)
    request = json.loads(adb.files[ROOT + '/request.json'])['parameters']
    assert request['pipeline']['stages']['next']['artifact'].startswith(ROOT + '/payload/input-')
    assert result['outputs'] == {'Out': str(out)} and out.read_bytes() == b'readback'
    assert result['transport']['uploaded_bytes'] == 15
    assert len([v for v in adb.transfers if v[0] == 'push']) == 2
    assert adb.files[request['spirv']] == b'spirv'
    assert adb.files[request['resources'][0]['input']] == b'spirv'
    assert result['execution_conditions']['before']['thermal_status'] == 0
    assert any('timeout -s KILL 17' in s for s in adb.scripts)
    assert adb.scripts[-1] == 'rm -rf -- ' + ROOT
    assert parameters['spirv'] == str(artifact)


def test_telemetry_time_is_excluded_from_transfer_measurement(monkeypatch, tmp_path):
    from cyshaderforge import android_transport

    clock = [0.0]
    monkeypatch.setattr(android_transport.time, 'monotonic', lambda: clock[0])
    adb = FakeAdb()

    def telemetry():
        clock[0] += 5
        return {'thermal_status': 0}

    adb.telemetry = telemetry
    artifact = tmp_path / 'shader.spv'
    artifact.write_bytes(b'spirv')
    result = adb.invoke(
        artifact, ROOT, tmp_path / 'logs', {'spirv': str(artifact), 'resources': [{'output': str(tmp_path / 'out')}]}
    )
    assert result['transport']['upload_wall_ms'] == 0 and clock[0] == 10


@pytest.mark.parametrize('failure', ['timeout', 'undeclared'])
def test_transport_failure_still_stops_and_cleans_owned_job(tmp_path, failure):
    adb = FakeAdb()
    adb.code = 137 if failure == 'timeout' else 0
    adb.forge = failure == 'undeclared'
    artifact = tmp_path / 'shader.spv'
    artifact.write_bytes(b'spirv')
    with pytest.raises((ValueError, CyToolError)):
        adb.invoke(
            artifact,
            ROOT,
            tmp_path / 'logs',
            {'spirv': str(artifact), 'resources': [{'output': str(tmp_path / 'out')}]},
        )
    assert adb.scripts[-1] == 'rm -rf -- ' + ROOT
    assert '/proc/$pid/cmdline' in adb.scripts[-2]


def test_quest_performance_levels_are_verified_and_restored():
    import pytest
    from types import SimpleNamespace
    from cyshaderforge.android_transport import Adb

    props = {'debug.oculus.cpuLevel': '', 'debug.oculus.gpuLevel': '2'}
    refuse = []

    def shell(script, check=True, **_):
        words = script.split()
        if words[0] == 'setprop':
            if words[1] not in refuse:
                props[words[1]] = '' if words[2] == '""' else words[2]
            return SimpleNamespace(stdout='')
        return SimpleNamespace(stdout=props[words[1]] + '\n')

    adb = object.__new__(Adb)
    adb.shell = shell
    previous = adb.set_levels({'cpu': 4, 'gpu': 5})
    assert previous == {'cpu': '', 'gpu': '2'} and props == {'debug.oculus.cpuLevel': '4', 'debug.oculus.gpuLevel': '5'}
    assert adb.restore_levels(previous) == {'cpu': '', 'gpu': '2'}
    refuse.append('debug.oculus.gpuLevel')
    with pytest.raises(Exception, match='refused'):
        adb.set_levels({'cpu': 3, 'gpu': 3})
    assert props == {'debug.oculus.cpuLevel': '', 'debug.oculus.gpuLevel': '2'}  # rolled back
    with pytest.raises(ValueError):
        adb.set_levels({'cpu': 6, 'gpu': 1})
