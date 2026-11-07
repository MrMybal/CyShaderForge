"""Opt-in real MCP texture proof/export lifecycle, with explicit optional physical trials."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time

import pytest
from cyshaderforge import unreal
from cyshaderforge.project import ROOT, digest, write_json


@pytest.mark.skipif(not os.getenv('CYSF_TEXTURE_CAMPAIGN'), reason='Explicit qualified texture campaign required')
def test_texture_mcp_validation_memory_export_cleanup_reopen(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.unreal_android_campaign import inspect

    source = Path(os.environ['CYSF_TEXTURE_CAMPAIGN']).resolve()
    saved = inspect(source)
    rows = []
    for row, item in zip(saved['plan']['items'], saved['campaign']['items']):
        working = tmp_path / 'inputs' / row['id']
        unreal.snapshot(source / row['experiment'], working)
        rows.append(
            {
                'id': row['id'],
                'kind': 'texture_compute',
                'experiment': str(working),
                'variant': row['variant'],
                'apk': str(source / row['apk']),
                'compute_plan': row['compute_plan'],
                'validation_id': item['attempts'][-1]['validation_id'],
            }
        )
    live = os.getenv('CYSF_TEXTURE_NEW_TRIAL') == '1'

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

                async def call(op, p):
                    response = await client.call_tool('op_' + op, {'parameters': p})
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

                prompt = await call(
                    'unreal_prepare', {'experiment': rows[0]['experiment'], 'parent': rows[0]['variant']}
                )
                assert prompt['prompt']['android_texture_workload']['operation'] == 'unreal_android_texture_validate'
                if live:
                    result = await call(
                        'unreal_android_texture_validate',
                        {k: rows[0][k] for k in ('experiment', 'variant', 'apk', 'compute_plan')},
                    )
                    assert result['passed']
                    rows[0]['validation_id'] = result['validation']['id']
                    write_json(tmp_path / 'live-validation.json', result)
                created = await call('unreal_android_campaign_create', {'items': rows})
                root = Path(created['directory'])
                assert created['counts'] == {'passed': 1, 'rejected_outputs': 3}
                assert all(i['attempts'][0]['origin'] == 'retained' for i in created['campaign']['items'])
                preview = await call('unreal_android_campaign_preview', {'campaign': str(root)})
                assert preview['selected_count'] == preview['processes'] == preview['planned_readbacks'] == 0
                checked = await call(
                    'unreal_android_campaign_run', {'campaign': str(root), 'android_device': 'CYSF_NO_DEVICE_OFFLINE'}
                )
                assert checked['campaign'] == created['campaign']
                await call(
                    'unreal_android_campaign_export', {'campaign': str(root), 'destination': str(tmp_path / 'export')}
                )
                await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not root.exists()
                reopened = await call('unreal_android_campaign_inspect', {'campaign': str(tmp_path / 'export')})
                assert reopened['counts'] == checked['counts']
                assert not (await client.call_tool('cy_finish_task', {})).isError
        final = inspect(tmp_path / 'export')
        for name, sha in json.loads((tmp_path / 'export/checksums.json').read_text()).items():
            assert digest(tmp_path / 'export' / name) == sha
        dataset = json.loads((tmp_path / 'dataset/manifest.json').read_text())
        assert dataset['examples'] == 4 and dataset['outcomes'] == {'validated_only': 1, 'rejected_host_validation': 3}
        memory = json.loads((tmp_path / 'memory/memory.json').read_text())
        assert all(p['statistics']['wins'] == 0 for p in memory['patterns'].values())
        write_json(
            tmp_path / 'qualification.json',
            {
                'real_mcp': True,
                'new_device_trials': 3 if live else 0,
                'counts': final['counts'],
                'export_cleanup_reopen': True,
                'memory_outcomes': dataset['outcomes'],
                'memory_wins': 0,
                'benchmarked': False,
                'gain_claim': None,
            },
        )

    asyncio.run(exercise())
