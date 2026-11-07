"""Real hardware integration. Enable explicitly with CYSF_GPU_TEST=1."""

import json
import os
from pathlib import Path
import time
import pytest
from cyshaderforge.project import ROOT
from cyshaderforge.project import write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge.history import History
from test_runtime import wait

pytestmark = [pytest.mark.gpu, pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real GPU test')]


def test_complete_sdk_cycle_and_resume(tmp_path):
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    data = tmp_path / 'runtime'
    with create_runtime(data) as runtime:
        credentials = runtime.create_client('SDK test')
        actor = runtime.authenticate(credentials['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
        demo = 'project.vulkan.cysf.json' if backend == 'vulkan' else 'project.cysf.json'
        original = invoke(
            'run',
            {
                'project': str(ROOT / 'app/demo' / demo),
                'adapter': adapter,
                'conditions': 'pytest hardware integration; uncontrolled clocks',
            },
        )
        root = original['experiment']
        prompt = invoke('prepare', {'experiment': root, 'strategy': 'loop_unroll'})
        assert prompt['prompt']['hardware']['software'] is False
        candidate = invoke(
            'propose',
            {
                'experiment': root,
                'parent': prompt['parent'],
                'code': (ROOT / 'app/demo/variants/unrolled.hlsl').read_text(),
                'adapter': adapter,
                'provider': 'SDK-fixture',
                'model': 'none',
                'changes': 'Deterministic test, not an LLM inference',
            },
        )
        record = next(v for v in candidate['report']['variants'] if v['id'] == candidate['variant'])
        assert record['status'] in {'valid_improved', 'valid_intermediate', 'valid_unstable'}
        regrouped_code = (
            (ROOT / 'app/demo/variants/unrolled.hlsl')
            .read_text()
            .replace('numthreads(64, 1, 1)', 'numthreads(128, 1, 1)')
        )
        assert 'numthreads(128, 1, 1)' in regrouped_code
        regrouped = invoke(
            'propose',
            {
                'experiment': root,
                'code': regrouped_code,
                'adapter': adapter,
                'parent': prompt['parent'],
                'changes': 'Test reflected dispatch coverage on partial groups',
            },
        )
        assert regrouped['report']['variants'][-1]['status'].startswith('valid_')
        bad = invoke(
            'propose',
            {'experiment': root, 'code': (ROOT / 'app/demo/variants/incorrect.hlsl').read_text(), 'adapter': adapter},
        )
        rejected = next(v for v in bad['report']['variants'] if v['id'] == bad['variant'])
        assert rejected['status'] == 'rejected_validation' and rejected['result']['benchmarks'] == {}
        invalid = invoke('propose', {'experiment': root, 'code': 'This is not HLSL', 'adapter': adapter})
        assert invalid['report']['variants'][-1]['status'] == 'rejected_error'
        selected = candidate['variant']
    # Authenticate the same client after restart: no privilege or ownership bypass.
    with create_runtime(data) as runtime:
        actor = runtime.authenticate(credentials['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(runtime, actor, runtime.submit(actor, session, 'select', {'experiment': root, 'variant': selected}))
        assert job['state'] == 'Completed'
        destination = tmp_path / 'export'
        job = wait(
            runtime,
            actor,
            runtime.submit(actor, session, 'export', {'experiment': root, 'destination': str(destination)}),
        )
        assert job['state'] == 'Completed', job.get('error')
        assert (destination / ('shader.spv' if backend == 'vulkan' else 'shader.dxil')).is_file()
        receipt = json.loads((destination / 'integration-result.json').read_text())
        assert receipt['variant'] == selected and receipt['parent'] == prompt['parent']
        with History(destination / 'experiment', writable=False) as moved:
            original = moved.get(moved.setting('baseline'))
            compilation = original['result']['compilation']
            assert Path(compilation.get('artifact', compilation.get('dxil'))).is_file()
        job = wait(
            runtime, actor, runtime.submit(actor, session, 'prepare', {'experiment': str(destination / 'experiment')})
        )
        assert job['state'] == 'Completed'


@pytest.mark.parametrize('dtype,hlsl,fmt', [('float32', 'float', 'f'), ('int32', 'int', 'i')])
def test_scalar_float_and_signed_buffers(tmp_path, dtype, hlsl, fmt):
    import struct

    directory = tmp_path / 'project'
    directory.mkdir()
    source = f'''StructuredBuffer<{hlsl}> Input : register(t0);
RWStructuredBuffer<{hlsl}> Output : register(u0);
cbuffer Params : register(b0) {{ uint Count; uint A; uint B; uint C; }};
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) {{
 if(id.x<Count) Output[id.x]=Input[id.x]*2+1;
}}'''
    (directory / 'shader.hlsl').write_text(source)
    values = [x * 0.25 if fmt == 'f' else x for x in range(-32, 33)]
    (directory / 'expected.bin').write_bytes(struct.pack('<' + fmt * 65, *[v * 2 + 1 for v in values]))
    project = {
        'schemaVersion': 1,
        'name': 'typed buffer ' + dtype,
        'backend': os.getenv('CYSF_TEST_BACKEND', 'd3d12'),
        'source': {'file': 'shader.hlsl', 'entry': 'main', 'profile': 'cs_6_0', 'options': ['-O3']},
        'resources': [
            {'name': 'Input', 'kind': 'srv', 'register': 0, 'dtype': dtype},
            {'name': 'Output', 'kind': 'uav', 'register': 0, 'dtype': dtype},
        ],
        'tests': [
            {
                'id': 'partial',
                'count': 65,
                'constants': [65, 0, 0, 0],
                'buffers': {'Input': {'values': values}, 'Output': {'generator': 'fill', 'value': -123}},
                'expected': {'Output': 'expected.bin'},
            }
        ],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {
            'allow_precision_change': False,
            'allow_approximation': False,
            'allow_thread_group_change': True,
        },
        'benchmark': {
            'cases': ['partial'],
            'warmup': 2,
            'repetitions': 5,
            'rounds': 2,
            'max_cv': 0.2,
            'min_gain': 0.03,
        },
    }
    write_json(directory / 'project.cysf.json', project)
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('typed buffers')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(
            runtime,
            actor,
            runtime.submit(
                actor,
                session,
                'run',
                {'project': str(directory / 'project.cysf.json'), 'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0'))},
            ),
        )
        assert job['state'] == 'Completed', job.get('error')
        assert job['outputs']['report']['variants'][0]['result']['validation']['partial']['oracle']['passed']
