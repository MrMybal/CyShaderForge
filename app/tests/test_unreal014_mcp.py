"""Real custom Material inputs over CyToolsCore MCP, including cleanup and restart."""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import pytest
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge import unreal, unreal_jobs, unreal_material_inputs as inputs


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor/GPU test')
@pytest.mark.parametrize('adapter', [0, 1])
def test_mcp_parameterized_material_custom_inputs_cleanup_resume(tmp_path, adapter):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 180,
    }
    hardware = {'backend': 'd3d12', 'adapter': adapter}
    vendor = 4318 if adapter == 0 else 4098
    suite = inputs.validate(
        {
            'schemaVersion': 1,
            'oracle': 'linear_emissive_v1',
            'cases': [
                inputs.DEFAULT['cases'][0],
                {'id': 'hdr_custom', 'color': [16, -0.125, 0.75], 'gain': 0.125, 'bias': [0.0625, -0.5, 1]},
                {'id': 'half_rounding', 'color': [15.9375] * 3, 'gain': 15.9375, 'bias': [0.0625] * 3},
            ],
        }
    )

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            env={**os.environ, 'CYSF_MEMORY_DIR': str(tmp_path / 'memory')},
            cwd=str(ROOT),
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()

                async def call(operation, p):
                    result = await client.call_tool('op_' + operation, {'parameters': p})
                    assert not result.isError, result
                    job = result.structuredContent['result']
                    deadline = time.monotonic() + 240
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                fixture = await call(
                    'unreal_capture',
                    {'kind': 'material_parameters_fixture', 'material_inputs': suite, **native, **hardware},
                )
                assert (
                    fixture['metadata']['material_context']['input_suite'] == suite
                    and not fixture['metadata']['outputs_validated']
                )
                index = str(Path(fixture['directory']) / 'material-capture.json')
                rows = await call(
                    'unreal_jobs', {'source': index, 'shader_type': 'FCysfMaterialPreviewPS', 'permutation': 0}
                )
                assert rows['total'] == 1
                batch = await call('unreal_batch_create', {'source': index, 'job_ids': [rows['jobs'][0]['id']]})
                await call(
                    'unreal_batch_export',
                    {'batch': batch['directory'], 'destination': str(tmp_path / 'pending-export')},
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError
                write_json(tmp_path / 'finish-pending.json', finished.structuredContent)
                assert not Path(fixture['directory']).exists() and not Path(batch['directory']).exists()
                shutil.copytree(tmp_path / 'pending-export', tmp_path / 'resumed')
                completed = await call('unreal_batch_run', {'batch': str(tmp_path / 'resumed'), **native})
                assert completed['counts'] == {'compiled': 1}
                experiment = tmp_path / 'resumed' / completed['batch']['jobs'][0]['attempts'][-1]['experiment']
                prepared = await call('unreal_prepare', {'experiment': str(experiment)})
                assert prepared['prompt']['host_workload']['id'] == inputs.WORKLOAD
                assert prepared['prompt']['material_context']['input_suite'] == suite
                code = prepared['prompt']['source']
                good = await call(
                    'unreal_propose',
                    {
                        'experiment': str(experiment),
                        'code': code + '\n// MCP parameterized equivalent control\n',
                        **native,
                    },
                )
                valid = await call(
                    'unreal_validate', {'experiment': str(experiment), 'variant': good['variant'], **native, **hardware}
                )
                assert valid['passed'] and valid['validation']['receipt']['hardware']['vendor_id'] == vendor
                assert valid['validation']['receipt']['oracle_quantization'] == inputs.QUANTIZATION
                assert len(valid['validation']['receipt']['cases']) == 15
                wrong, count = re.subn(r'\bMainPS\s*\(', 'CysfOriginalEntry(', code)
                assert count == 1
                wrong += '\nfloat4 MainPS(float4 P:SV_Position):SV_Target0 {return saturate(CysfOriginalEntry(P));}\n'
                candidate = await call('unreal_propose', {'experiment': str(experiment), 'code': wrong, **native})
                rejected = await call(
                    'unreal_validate',
                    {'experiment': str(experiment), 'variant': candidate['variant'], **native, **hardware},
                )
                assert not rejected['passed'] and rejected['validation']['state'] == 'rejected_outputs'
                cases = rejected['validation']['receipt']['cases']
                assert all(c['passed'] for c in cases if c['input_id'] == 'default')
                assert all(not c['passed'] for c in cases if c['input_id'] == 'half_rounding')
                await call(
                    'unreal_export', {'experiment': str(experiment), 'destination': str(tmp_path / 'experiment-export')}
                )
                await call(
                    'unreal_batch_export',
                    {'batch': str(tmp_path / 'resumed'), 'destination': str(tmp_path / 'completed-export')},
                )
                dataset = await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert dataset['manifest']['outcomes'] == {
                    'compile_only': 2,
                    'validated_only': 1,
                    'rejected_host_validation': 1,
                }
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'workload': inputs.WORKLOAD,
                        'input_suite': suite,
                        'requested_adapter': adapter,
                        'good_passed': True,
                        'wrong_rejected': True,
                        'hardware': valid['validation']['receipt']['hardware'],
                        'asset_retained': True,
                        'memory_labels': dataset['manifest']['outcomes'],
                    },
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError
                write_json(tmp_path / 'finish-final.json', finished.structuredContent)

    asyncio.run(exercise())
    assert unreal_jobs.inspect(tmp_path / 'pending-export')['counts'] == {'pending': 1}
    assert unreal_jobs.inspect(tmp_path / 'completed-export')['counts'] == {'compiled': 1}
    report = unreal.report(tmp_path / 'experiment-export/experiment')
    assert report['capture']['material_context']['input_suite'] == suite
    assert report['variants'][-1]['result']['host_validations'][-1]['state'] == 'rejected_outputs'
    dataset = next((tmp_path / 'dataset').glob('*.jsonl'))
    assert all(
        json.loads(line)['capture']['material_context']['input_suite'] == suite
        for line in dataset.read_text(encoding='utf8').splitlines()
    )
    for root in (tmp_path / 'pending-export', tmp_path / 'completed-export', tmp_path / 'experiment-export'):
        assert all(digest(root / p) == sha for p, sha in json.loads((root / 'checksums.json').read_text()).items())
