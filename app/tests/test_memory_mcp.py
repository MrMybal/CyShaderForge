"""Real MCP transport with synthetic saved evidence; no GPU or editor required."""

import asyncio
import os
import sys
import time
from pathlib import Path
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.memory import TransformationMemory
from test_memory import experiment, RECIPE


def test_mcp_memory_survives_task_cleanup_and_server_restart(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = tmp_path / 'experiment'
    vid = experiment(root)
    memory = tmp_path / 'memory'

    async def exercise(record):
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env={**os.environ, 'CYSF_MEMORY_DIR': str(memory)},
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                assert {'op_memory_record', 'op_memory_search', 'op_memory_export'} <= names

                async def invoke(operation, parameters):
                    response = await client.call_tool('op_' + operation, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 30
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.02)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                if record:
                    result = await invoke(
                        'memory_record', {'experiment': str(root), 'variant': vid, 'transformation': RECIPE}
                    )
                    assert result['recorded']
                result = await invoke('memory_search', {'query': 'invariant'})
                assert result['matches'][0]['statistics']['wins'] == 1
                if not record:
                    await invoke('memory_export', {'destination': str(tmp_path / 'dataset')})
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError, finished
                write_json(
                    tmp_path / ('finish-first.json' if record else 'finish-restart.json'), finished.structuredContent
                )

    asyncio.run(exercise(True))
    assert (memory / 'memory.json').is_file()
    asyncio.run(exercise(False))
    assert (tmp_path / 'dataset/examples.jsonl').is_file()
    assert TransformationMemory(memory).search()['matches'][0]['statistics']['attempts'] == 1


def test_cli_outputs_utf8_json_with_french_recipe_titles(tmp_path):
    import json
    import subprocess

    root = tmp_path / 'experiment'
    vid = experiment(root)
    recipe = {**RECIPE, 'title': 'Réutiliser une donnée déjà chargée'}
    TransformationMemory(tmp_path / 'memory').record(root, vid, recipe)
    process = subprocess.run(
        [
            sys.executable,
            str(ROOT / 'app/cysf.py'),
            '--data-dir',
            str(tmp_path / 'runtime'),
            '--memory-dir',
            str(tmp_path / 'memory'),
            'memory-search',
            '--query',
            'Réutiliser',
        ],
        cwd=ROOT,
        capture_output=True,
        encoding='utf8',
        timeout=30,
    )
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)['matches'][0]['definition']['title'] == recipe['title']
