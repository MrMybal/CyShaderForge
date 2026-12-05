"""Actual CyToolsCore jobs and CLI, without a GPU or inference provider."""

import json
import os
from pathlib import Path

from cyshaderforge.project import digest, write_json
from cyshaderforge.tool import create_runtime
from test_runtime import wait
from test_unreal import capture


def test_sdk_scan_query_and_unreal_prepare_automatically_expose_duplicates(tmp_path, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError('Static function discovery probed a GPU')

    monkeypatch.setattr('cyshaderforge.tool.create_backend', forbidden)
    root = capture(tmp_path)
    code = '\n'.join(f'float F{i}(float x{i}){{return x{i}*x{i};}}' for i in range(50))
    (root / 'source.hlsl').write_text(code)
    manifest = json.loads((root / 'capture.json').read_text())
    manifest['files']['source.hlsl'] = digest(root / 'source.hlsl')
    write_json(root / 'capture.json', manifest)
    with create_runtime(tmp_path / 'jobs', function_index_dir=tmp_path / 'index') as runtime:
        actor = runtime.authenticate(runtime.create_client('test')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        a = call('functions_scan', {'sources': [str(root / 'capture.json')]})
        assert a['report']['renamed_groups'][0]['variants'] == 50
        b = call('functions_query', {'query': 'F0', 'limit': 100})
        assert len(b['groups'][0]['renamed_matches']) == 49
        imported = call('unreal_import', {'capture': str(root)})
        assert (Path(imported['experiment']) / 'functions.json').is_file()
        prompt = call('unreal_prepare', {'experiment': imported['experiment']})['prompt']
        assert prompt['function_reuse']['available']
        assert prompt['function_reuse']['renamed_groups'][0]['variants'] == 50
        assert not prompt['function_reuse']['validated']


def test_cli_scans_without_compiling_or_copying_shader(tmp_path, capsys):
    from cyshaderforge.cli import main

    p = tmp_path / 'a.hlsl'
    p.write_text('float F(float x){return x*x;}')
    args = ['--data-dir', str(tmp_path / 'jobs'), '--function-index-dir', str(tmp_path / 'index')]
    assert main([*args, 'functions-scan', str(p)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['report']['function_definitions'] == 1
    assert main([*args, 'functions-query', '--query', 'F']) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['groups'][0]['name'] == 'F'


def test_real_mcp_function_operations_and_index_survive_workspace_cleanup(tmp_path, monkeypatch):
    import asyncio
    import sys
    import time
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.project import ROOT

    monkeypatch.setenv('CYSF_FUNCTION_INDEX_DIR', str(tmp_path / 'mcp-index'))
    p = tmp_path / 'source.hlsl'
    p.write_text('float F(float x){return x*x;} float G(float y){return y*y;}')

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env={
                **os.environ,
                'CYSF_FUNCTION_INDEX_DIR': str(tmp_path / 'mcp-index'),
                'CYSF_MEMORY_DIR': str(tmp_path / 'mcp-memory'),
            },
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                assert {'op_functions_scan', 'op_functions_query'} <= names

                async def invoke(name, parameters):
                    response = await client.call_tool('op_' + name, {'parameters': parameters})
                    assert not response.isError
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 30
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.05)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                scan = await invoke('functions_scan', {'sources': [str(p)]})
                assert scan['report']['renamed_groups'][0]['variants'] == 2
                found = await invoke('functions_query', {'query': 'F'})
                assert found['groups'][0]['renamed_matches'][0]['name'] == 'G'
                await client.call_tool('cy_finish_task', {})

    asyncio.run(exercise())
    from cyshaderforge.function_index import FunctionIndex

    assert FunctionIndex(tmp_path / 'mcp-index').query('F')['groups']
    assert p.is_file()
    p.unlink()
    cached = FunctionIndex(tmp_path / 'mcp-index').query('F')['groups'][0]
    assert not cached['locations'][0]['source_available'] and not cached['validated']
