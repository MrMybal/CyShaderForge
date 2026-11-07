"""Real installed UE 5.5 compiler through MCP, resumable batches, no GPU benchmark."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import time
import pytest
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge import unreal_jobs


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor test')
def test_mcp_batch_export_cleanup_resume_and_reexport(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    index = ROOT / 'data/reports/unreal55/postprocess-capture/material-capture.json'
    rows = unreal_jobs.inventory(index)['jobs']
    selected = [
        r['id']
        for r in rows
        if r['selection']['shader_type'] == 'FPostProcessMaterialPS' and r['selection']['permutation'] in (0, 2)
    ]
    assert len(selected) == 2
    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 180,
    }

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {r.name for r in (await client.list_tools()).tools}
                assert {
                    'op_unreal_jobs',
                    'op_unreal_batch_create',
                    'op_unreal_batch_run',
                    'op_unreal_batch_export',
                    'op_unreal_validate',
                    'op_unreal_workloads',
                } <= names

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

                inventory = await call('unreal_jobs', {'source': str(index), 'family': 'material', 'stage': 'pixel'})
                assert inventory['total'] == 2
                original = await call('unreal_batch_create', {'source': str(index), 'job_ids': selected})
                partial = await call('unreal_batch_run', {'batch': original['directory'], 'max_jobs': 1, **native})
                assert partial['counts'] == {'compiled': 1, 'pending': 1}
                await call(
                    'unreal_batch_export', {'batch': original['directory'], 'destination': str(tmp_path / 'export')}
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-first.json', finished.structuredContent)
                assert not Path(original['directory']).exists()
                shutil.copytree(tmp_path / 'export', tmp_path / 'resumed')
                complete = await call('unreal_batch_run', {'batch': str(tmp_path / 'resumed'), **native})
                assert complete['counts'] == {'compiled': 2} and complete['finished']
                assert [len(j['attempts']) for j in complete['batch']['jobs']] == [1, 1]
                await call(
                    'unreal_batch_export',
                    {'batch': str(tmp_path / 'resumed'), 'destination': str(tmp_path / 'resumed-export')},
                )
                finished = await client.call_tool('cy_finish_task', {})
                write_json(tmp_path / 'finish-resumed.json', finished.structuredContent)

    asyncio.run(exercise())
    for path in (tmp_path / 'export', tmp_path / 'resumed-export'):
        hashes = json.loads((path / 'checksums.json').read_text(encoding='utf8'))
        assert all(digest(path / p) == sha for p, sha in hashes.items())
    assert unreal_jobs.inspect(tmp_path / 'export')['counts'] == {'compiled': 1, 'pending': 1}
    assert unreal_jobs.inspect(tmp_path / 'resumed-export')['counts'] == {'compiled': 2}
