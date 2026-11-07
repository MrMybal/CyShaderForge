"""Opt-in real MCP/Quest packaged Global Shader qualification, using a prior roundtrip."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time
import pytest
from cyshaderforge.project import ROOT, write_json

pytestmark = [
    pytest.mark.gpu,
    pytest.mark.android,
    pytest.mark.unreal,
    pytest.mark.skipif(
        os.getenv('CYSF_UNREAL_ANDROID_TEST') != '1', reason='Explicit Unreal/Quest qualification required'
    ),
]


def test_packaged_android_mcp_export_cleanup_and_memory(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge import unreal
    from cyshaderforge.history import History

    directory = Path(os.environ['CYSF_UNREAL_ANDROID_QUALIFICATION']).resolve()
    qualification = json.loads((directory / 'qualification.json').read_text())
    assert qualification['correct_validated'] and qualification['incorrect_rejected']
    with History(directory / 'export/experiment', writable=False) as h:
        good = (h.source_dir(qualification['correct_variant']) / 'source.hlsl').read_text(encoding='utf8')
    apks = {
        role: json.loads((directory / (role + '-apk/package.json')).read_text(encoding='utf-8-sig'))['apk']
        for role in ('original', 'correct')
    }
    capture = json.loads((directory / 'capture/cook.json').read_text())['captures'][0]['directory']
    native = {
        'engine_root': str(Path(os.environ['CYSF_UE_ENGINE']).resolve()),
        'host_project': str(Path(os.environ['CYSF_UE_HOST']).resolve()),
        'worker_timeout': 300,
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

                async def call(operation, parameters):
                    response = await client.call_tool('op_' + operation, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 400
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                imported = await call('unreal_import', {'capture': str(directory / 'capture' / capture)})
                experiment = imported['experiment']
                compiled = await call('unreal_propose', {'experiment': experiment, 'code': good, **native})
                result = await call(
                    'unreal_android_validate',
                    {
                        'experiment': experiment,
                        'variant': compiled['variant'],
                        'baseline_apk': apks['original'],
                        'candidate_apk': apks['correct'],
                        'android_device': os.getenv('CYSF_ANDROID_DEVICE', ''),
                        'worker_timeout': 120,
                    },
                )
                assert result['passed'] and result['validation']['receipt']['independently_verified']
                prompt = await call('unreal_prepare', {'experiment': experiment})
                assert prompt['prompt']['android_validation_feedback'][-1]['state'] == 'passed'
                memory = await call('memory_record', {'experiment': experiment, 'variant': compiled['variant']})
                assert memory['outcome'] == 'validated_only' and memory['pattern']['statistics']['wins'] == 0
                exported = await call(
                    'unreal_export', {'experiment': experiment, 'destination': str(tmp_path / 'export')}
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not Path(experiment).exists()
                saved = unreal.report(Path(exported['directory']) / 'experiment')
                assert saved['variants'][-1]['result']['android_validations'][-1]['state'] == 'passed'
                await call('unreal_inspect', {'experiment': str(tmp_path / 'export/experiment')})
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'real_mcp': True,
                        'real_android_gpu': True,
                        'export_cleanup_resume': True,
                        'android': result['validation']['receipt']['android'],
                        'memory_outcome': memory['outcome'],
                        'gain_claim': None,
                    },
                )

    asyncio.run(exercise())
