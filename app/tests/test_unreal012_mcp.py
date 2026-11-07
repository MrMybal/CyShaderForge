"""Native cross-target capture/proposals over MCP, with durable exports before task cleanup."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import time
import pytest
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge import unreal_jobs, unreal


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor test')
def test_mcp_targeted_capture_resume_proposals_and_memory(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 90,
    }
    selections = [
        {'shader_type': 'FCysfSmokeCS', 'permutation': 0, 'shader_format': f} for f in ('PCD3D_SM6', 'SF_VULKAN_SM6')
    ]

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
                assert 'op_unreal_capture_set' in {t.name for t in (await client.list_tools()).tools}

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

                captured = await call('unreal_capture_set', {'selections': selections, **native})
                inventory = await call('unreal_jobs', {'source': captured['index']})
                assert inventory['total'] == 2 and len(inventory['coverage']['cells']) == 2
                original = await call(
                    'unreal_batch_create',
                    {'source': captured['index'], 'job_ids': [r['id'] for r in inventory['jobs']]},
                )
                partial = await call('unreal_batch_run', {'batch': original['directory'], 'max_jobs': 1, **native})
                assert partial['counts'] == {'compiled': 1, 'pending': 1}
                await call(
                    'unreal_batch_export', {'batch': original['directory'], 'destination': str(tmp_path / 'export')}
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-first.json', finished.structuredContent)
                assert not Path(captured['directory']).exists() and not Path(original['directory']).exists()
                shutil.copytree(tmp_path / 'export', tmp_path / 'resumed')
                completed = await call('unreal_batch_run', {'batch': str(tmp_path / 'resumed'), **native})
                assert completed['counts'] == {'compiled': 2} and all(
                    len(r['attempts']) == 1 for r in completed['batch']['jobs']
                )
                selected = next(
                    r for r in completed['batch']['jobs'] if r['selection']['shader_format'] == 'SF_VULKAN_SM6'
                )
                experiment = tmp_path / 'resumed' / selected['attempts'][-1]['experiment']
                prepared = await call('unreal_prepare', {'experiment': str(experiment)})
                assert prepared['prompt']['selection']['shader_format'] == 'SF_VULKAN_SM6'
                original_code = prepared['prompt']['source']
                good = await call(
                    'unreal_propose',
                    {
                        'experiment': str(experiment),
                        'code': original_code + '\n// CYSF MCP compile-only control\n',
                        **native,
                    },
                )
                assert next(v for v in good['report']['variants'] if v['id'] == good['variant'])['status'] == 'compiled'
                wrong = await call(
                    'unreal_propose',
                    {
                        'experiment': str(experiment),
                        'code': original_code + '\nCYSF_DELIBERATE_SYNTAX_ERROR\n',
                        **native,
                    },
                )
                assert (
                    next(v for v in wrong['report']['variants'] if v['id'] == wrong['variant'])['status']
                    == 'rejected_compile'
                )
                await call(
                    'unreal_export', {'experiment': str(experiment), 'destination': str(tmp_path / 'experiment-export')}
                )
                dataset = await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert dataset['manifest']['outcomes'] == {'compile_only': 1, 'rejected_compile': 1}
                write_json(tmp_path / 'dataset-result.json', dataset)
                await call(
                    'unreal_batch_export',
                    {'batch': str(tmp_path / 'resumed'), 'destination': str(tmp_path / 'resumed-export')},
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-final.json', finished.structuredContent)

    asyncio.run(exercise())
    assert unreal_jobs.inspect(tmp_path / 'export')['counts'] == {'compiled': 1, 'pending': 1}
    assert unreal_jobs.inspect(tmp_path / 'resumed-export')['counts'] == {'compiled': 2}
    assert [v['status'] for v in unreal.report(tmp_path / 'experiment-export/experiment')['variants']] == [
        'compiled',
        'compiled',
        'rejected_compile',
    ]
    for root in (tmp_path / 'export', tmp_path / 'resumed-export'):
        hashes = json.loads((root / 'checksums.json').read_text(encoding='utf8'))
        assert all(digest(root / p) == sha for p, sha in hashes.items())
