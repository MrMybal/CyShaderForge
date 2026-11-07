import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import time
import pytest
from cyshaderforge.project import ROOT, write_json, digest
from cyshaderforge import unreal
from cyshaderforge.tool import create_runtime
from test_runtime import wait


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor test')
def test_unreal_mcp_export_cleanup_and_resume(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    capture = ROOT / 'data/reports/unreal55/compile-matrix/material-pixel/capture'
    engine = os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5')
    host = str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject')
    native = {'engine_root': engine, 'host_project': host, 'worker_timeout': 180}

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                assert {
                    'op_unreal_capture',
                    'op_unreal_import',
                    'op_unreal_prepare',
                    'op_unreal_propose',
                    'op_unreal_export',
                    'op_unreal_stage',
                } <= names

                async def invoke(name, p):
                    result = await client.call_tool('op_' + name, {'parameters': p})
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

                original = await invoke('unreal_import', {'capture': str(capture)})
                context = await invoke('unreal_prepare', {'experiment': original['experiment']})
                assert context['prompt']['selection']['family'] == 'material'
                proposal = await invoke(
                    'unreal_propose',
                    {
                        'experiment': original['experiment'],
                        'code': context['prompt']['source'] + '\n// MCP candidate\n',
                        **native,
                    },
                )
                assert proposal['report']['variants'][-1]['status'] == 'compiled'
                await invoke(
                    'unreal_export', {'experiment': original['experiment'], 'destination': str(tmp_path / 'export')}
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(tmp_path / 'finish-receipt.json', finished.structuredContent)
                assert not Path(original['experiment']).exists()
                write_json(tmp_path / 'mcp-receipt.json', {'original_deleted': True, 'parent': proposal['variant']})
                return proposal['variant']

    parent = asyncio.run(exercise())
    exported = tmp_path / 'export'
    report = unreal.report(exported / 'experiment')
    assert len(report['variants']) == 2 and Path(report['variants'][-1]['result']['artifact']).is_relative_to(exported)
    checksums = json.loads((exported / 'checksums.json').read_text(encoding='utf8'))
    assert all(digest(exported / file) == sha for file, sha in checksums.items())
    working = tmp_path / 'resumed'
    shutil.copytree(exported / 'experiment', working)
    code = unreal.prepare(working, parent)['prompt']['source']
    with create_runtime(tmp_path / 'resume-runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('resume qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(
            runtime,
            actor,
            runtime.submit(
                actor,
                session,
                'unreal_propose',
                {'experiment': str(working), 'code': code + '\n// resumed branch\n', 'parent': parent, **native},
            ),
        )
        assert job['state'] == 'Completed', job.get('error')
        result = job['outputs']
        assert (
            result['report']['variants'][-1]['status'] == 'compiled'
            and result['report']['variants'][-1]['parent'] == parent
        )
        unreal.export(working, tmp_path / 'resumed-export')
    assert all(digest(exported / file) == sha for file, sha in checksums.items())
