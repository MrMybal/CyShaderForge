"""Real controlled Material replay over MCP, including batch asset snapshots and cleanup."""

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
from cyshaderforge import unreal, unreal_jobs


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor/GPU test')
def test_mcp_material_batch_asset_cleanup_replay_and_export(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 180,
    }
    hardware = {'backend': 'd3d12', 'adapter': 1}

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

                fixture = await call('unreal_capture', {'kind': 'material_fixture', **native, **hardware})
                index = str(Path(fixture['directory']) / 'material-capture.json')
                inventory = await call(
                    'unreal_jobs', {'source': index, 'shader_type': 'FCysfMaterialPreviewPS', 'permutation': 0}
                )
                assert inventory['total'] == 1 and not fixture['metadata']['outputs_validated']
                batch = await call('unreal_batch_create', {'source': index, 'job_ids': [inventory['jobs'][0]['id']]})
                assert (
                    batch['batch']['material_context']['asset_sha256']
                    == fixture['metadata']['material_context']['asset_sha256']
                )
                await call(
                    'unreal_batch_export',
                    {'batch': batch['directory'], 'destination': str(tmp_path / 'pending-export')},
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-pending.json', finished.structuredContent)
                assert not Path(fixture['directory']).exists() and not Path(batch['directory']).exists()
                shutil.copytree(tmp_path / 'pending-export', tmp_path / 'resumed')
                done = await call('unreal_batch_run', {'batch': str(tmp_path / 'resumed'), **native})
                assert done['counts'] == {'compiled': 1}
                experiment = tmp_path / 'resumed' / done['batch']['jobs'][0]['attempts'][-1]['experiment']
                prepared = await call('unreal_prepare', {'experiment': str(experiment)})
                assert prepared['prompt']['host_workload']['id'] == 'controlled_material_v1'
                assert (
                    prepared['prompt']['material_context']['asset_sha256']
                    == fixture['metadata']['material_context']['asset_sha256']
                )
                code = prepared['prompt']['source']
                good = await call(
                    'unreal_propose',
                    {'experiment': str(experiment), 'code': code + '\n// MCP material equivalent control\n', **native},
                )
                valid = await call(
                    'unreal_validate', {'experiment': str(experiment), 'variant': good['variant'], **native, **hardware}
                )
                assert valid['passed'] and valid['validation']['receipt']['hardware']['vendor_id'] == 4098
                assert len(valid['validation']['receipt']['cases']) == 5
                wrong, count = re.subn(r'\bMainPS\s*\(', 'CysfOriginalEntry(', code)
                assert count == 1
                wrong += '\nfloat4 MainPS(float4 P:SV_Position):SV_Target0 {return CysfOriginalEntry(P)+float4(0.125f,0,0,0);}\n'
                candidate = await call('unreal_propose', {'experiment': str(experiment), 'code': wrong, **native})
                rejected = await call(
                    'unreal_validate',
                    {'experiment': str(experiment), 'variant': candidate['variant'], **native, **hardware},
                )
                assert not rejected['passed'] and rejected['validation']['state'] == 'rejected_outputs'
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
                        'workload': 'controlled_material_v1',
                        'good_passed': True,
                        'wrong_rejected': True,
                        'hardware': valid['validation']['receipt']['hardware'],
                        'asset_retained': True,
                        'memory_labels': dataset['manifest']['outcomes'],
                    },
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-final.json', finished.structuredContent)

    asyncio.run(exercise())
    assert unreal_jobs.inspect(tmp_path / 'pending-export')['counts'] == {'pending': 1}
    assert unreal_jobs.inspect(tmp_path / 'completed-export')['counts'] == {'compiled': 1}
    report = unreal.report(tmp_path / 'experiment-export/experiment')
    assert report['variants'][-1]['result']['host_validations'][-1]['state'] == 'rejected_outputs'
    for root in (tmp_path / 'pending-export', tmp_path / 'completed-export', tmp_path / 'experiment-export'):
        hashes = json.loads((root / 'checksums.json').read_text())
        assert all(digest(root / p) == sha for p, sha in hashes.items())
