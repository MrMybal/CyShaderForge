"""Opt-in actual Quest/Android tests. No attached device is assumed by CPU CI."""

import asyncio
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time
import uuid
import pytest
from cyshaderforge.android_transport import Adb, runner_path
from cyshaderforge.project import ROOT, write_json, digest

pytestmark = [
    pytest.mark.gpu,
    pytest.mark.android,
    pytest.mark.skipif(os.getenv('CYSF_ANDROID_TEST') != '1', reason='Explicit Android device authorization required'),
]


def test_owned_android_cancel_and_device_deadline(tmp_path):
    adb = Adb(os.getenv('CYSF_ANDROID_DEVICE', ''))
    remote = adb.deploy(runner_path())
    root = '/data/local/tmp/cysf-run-' + uuid.uuid4().hex
    adb.shell('mkdir -p ' + root)
    # A native wait with an owned argv[0], no FIFO (denied by Quest SELinux), no GPU hang.
    command = 'exec -a ' + root + '/sleep /system/bin/sleep 30'
    try:
        adb.shell(
            'nohup sh -c '
            + shlex.quote(command)
            + ' > '
            + root
            + '/out 2>&1 < /dev/null & echo $! > '
            + root
            + '/run.pid'
        )
        time.sleep(0.2)
        assert 'alive' in adb.shell('pid=$(cat ' + root + '/run.pid); test -r /proc/$pid/cmdline && echo alive').stdout
        adb.cancel(root)
        time.sleep(0.2)
        assert (
            root
            not in adb.shell('pid=$(cat ' + root + '/run.pid); cat /proc/$pid/cmdline 2>/dev/null', check=False).stdout
        )
        started = time.monotonic()
        deadline = adb.shell(
            'timeout -s KILL 2 sh -c ' + shlex.quote('echo $$ > ' + root + '/run.pid; ' + command),
            timeout=7,
            check=False,
        )
        assert deadline.returncode in (124, 137) and time.monotonic() - started < 7
        assert (
            root
            not in adb.shell('pid=$(cat ' + root + '/run.pid); cat /proc/$pid/cmdline 2>/dev/null', check=False).stdout
        )
        write_json(
            tmp_path / 'qualification.json',
            {
                'device': adb.identity(),
                'owned_process_cancelled': True,
                'device_deadline_returncode': deadline.returncode,
                'gpu_hang_injected': False,
            },
        )
    finally:
        adb.cancel(root)
        adb.cleanup(root)


def test_android_processworker_cancellation_cleans_device(tmp_path):
    import threading
    from cytools_core.runtime import CancellationToken
    from cyshaderforge.android_backend import AndroidProcessWorker

    adb = Adb(os.getenv('CYSF_ANDROID_DEVICE', ''))
    worker = AndroidProcessWorker(adb, runner_path(), 60)
    # Substitute a CPU wait bridge while retaining the real parent lifecycle and ADB.
    bridge = """import json,sys,shlex
from cyshaderforge.android_transport import Adb
s=json.load(sys.stdin)['parameters']['_android'];a=Adb(s['device'],s['adb']);root=s['root']
a.shell('mkdir -p '+root)
a.shell('timeout -s KILL 30 sh -c '+shlex.quote('echo $$ > '+root+'/run.pid; exec -a '+root+'/sleep /system/bin/sleep 30'),timeout=35)
print(json.dumps({'ok':True}))
"""
    worker.command = [sys.executable, '-c', bridge]

    class Context:
        workspace = tmp_path
        cancellation = CancellationToken()

        def path(self, relative):
            value = tmp_path / relative
            value.parent.mkdir(parents=True, exist_ok=True)
            return value

        def log(self, *a, **k):
            pass

    context = Context()
    errors = []

    def run():
        try:
            worker.run(context, {})
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    root = None
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            root = worker.remote_root
            if (
                root
                and root
                in adb.shell(
                    'pid=$(cat ' + root + '/run.pid 2>/dev/null); cat /proc/$pid/cmdline 2>/dev/null', check=False
                ).stdout
            ):
                break
            time.sleep(0.1)
        else:
            pytest.fail('The owned Android wait did not start')
        context.cancellation.cancel()
        thread.join(12)
        assert not thread.is_alive() and errors and errors[0].code == 'Cancelled'
        assert worker.process is None and worker.remote_root is None
        assert 'absent' in adb.shell('test ! -d ' + root + ' && echo absent').stdout
        write_json(
            tmp_path / 'qualification.json',
            {
                'device': adb.identity(),
                'cytoolscore_cancellation': True,
                'host_bridge_stopped': True,
                'owned_remote_wait_stopped': True,
                'owned_directory_removed': True,
                'gpu_hang_injected': False,
            },
        )
    finally:
        context.cancellation.cancel()
        worker.stop()
        thread.join(12)
        if root:
            adb.cancel(root)
            adb.cleanup(root)


def test_current_android_build_compiles_validates_and_measures(tmp_path):
    from test_runtime import Context
    from cyshaderforge.android_backend import AndroidVulkanBackend
    from cyshaderforge.project import load_project, materialize
    from cyshaderforge.experiment import compare_outputs

    project = load_project(ROOT / 'app/demo/project.vulkan.cysf.json')
    project['benchmark'].update(warmup=2, repetitions=5)
    case = next(case for case in project['tests'] if case['id'] == 'partial_group')
    context = Context(tmp_path)
    backend = AndroidVulkanBackend(device=os.getenv('CYSF_ANDROID_DEVICE', ''))
    try:
        compiled = backend.compile(context, project, ROOT / 'app/demo', tmp_path / 'shader.spv')
        resources = materialize(project, case, ROOT / 'app/demo', tmp_path / 'io')
        result = backend.execute(context, compiled, case, resources, benchmark=True, directory=tmp_path / 'io')
        oracle = {name: str(ROOT / 'app/demo' / file) for name, file in case['expected'].items()}
        assert compare_outputs(project, oracle, result['outputs'])['passed']
        assert len(result['samples_us']) == 5 and all(t > 0 for t in result['samples_us'])
        assert result['transport']['uploaded_bytes'] > 0 and result['transport']['upload_wall_ms'] > 0
        assert result['execution_conditions']['before'] and result['execution_conditions']['after']
        write_json(
            tmp_path / 'qualification.json',
            {'environment': backend.environment(), 'measurement': result, 'oracle_passed': True, 'gain_claim': None},
        )
    finally:
        backend.gpu.stop()
        backend.compiler.stop()


@pytest.mark.parametrize('scenario', ['scalar', 'sequence-buffer', 'sequence-texture', 'descriptor-textures'])
def test_android_mcp_validate_export_cleanup_resume(tmp_path, scenario):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.experiment import report

    demo = tmp_path / 'demo'
    shutil.copytree(ROOT / 'app/demo', demo)
    project = (
        demo / 'project.vulkan.cysf.json'
        if scenario == 'scalar'
        else demo / 'advanced' / scenario / 'project.vulkan.cysf.json'
    )
    config = json.loads(project.read_text())
    config['benchmark'].update(warmup=2, repetitions=7, rounds=2)
    write_json(project, config)
    good = demo / 'variants/unrolled.hlsl' if scenario == 'scalar' else project.parent / 'correct.hlsl'
    bad = demo / 'variants/incorrect.hlsl' if scenario == 'scalar' else project.parent / 'incorrect.hlsl'
    target = {
        'execution_target': 'android',
        'backend': 'vulkan',
        'android_device': os.getenv('CYSF_ANDROID_DEVICE', ''),
    }

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env={**os.environ, 'CYSF_MEMORY_DIR': str(tmp_path / 'memory')},
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()

                async def call(op, parameters):
                    response = await client.call_tool('op_' + op, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 600
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                original = await call(
                    'run',
                    {
                        'project': str(project),
                        **target,
                        'conditions': 'Quest MCP qualification; USB; clocks not locked; XR load uncontrolled',
                    },
                )
                experiment = original['experiment']
                context = await call('prepare', {'experiment': experiment, 'strategy': 'loop_unroll'})
                assert context['prompt']['source'] and context['prompt']['hardware']['vendor_id'] == 20803
                correct = await call(
                    'propose',
                    {
                        'experiment': experiment,
                        'code': good.read_text(),
                        **target,
                        'provider': 'MCP-qualification',
                        'model': 'none',
                    },
                )
                assert correct['report']['variants'][-1]['status'].startswith('valid_')
                wrong = await call('propose', {'experiment': experiment, 'code': bad.read_text(), **target})
                assert wrong['report']['variants'][-1]['status'] == 'rejected_validation'
                destination = tmp_path / 'export'
                await call(
                    'export', {'experiment': experiment, 'variant': correct['variant'], 'destination': str(destination)}
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not Path(experiment).exists()
                retained = report(destination / 'experiment')
                assert retained['environment']['execution_target']['kind'] == 'android_adb'
                assert retained['environment']['os'].startswith('Android')
                for node in retained['variants']:
                    assert len(node['result']['validation']) == len(config['tests'])
                for measurement in (destination / 'experiment').rglob('measurement.json'):
                    value = json.loads(measurement.read_text())
                    assert len(value['samples_us']) == 7 and all(t > 0 for t in value['samples_us'])
                    assert value['execution_conditions']['before']
                    assert value['transport']['target'] == 'android_adb'
                    assert value['validation']['passed']
                    if scenario.startswith('sequence-'):
                        assert len(value['pass_samples_us']) == 3
                # Resume a persisted bundle after deletion of the original MCP workspace.
                resumed = await call(
                    'propose', {'experiment': str(destination / 'experiment'), 'code': good.read_text(), **target}
                )
                assert resumed['report']['variants'][-1]['status'].startswith('valid_')
                await call(
                    'export',
                    {
                        'experiment': str(destination / 'experiment'),
                        'variant': resumed['variant'],
                        'destination': str(tmp_path / 'resumed-export'),
                    },
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'scenario': scenario,
                        'hardware': retained['environment']['hardware'],
                        'device': retained['environment']['execution_target']['device'],
                        'tests': len(config['tests']),
                        'statuses': [n['status'] for n in retained['variants']],
                        'real_mcp': True,
                        'export_cleanup_resume': True,
                        'artifact_sha256': digest(destination / 'shader.spv'),
                        'gain_claim': None,
                    },
                )

    asyncio.run(exercise())
