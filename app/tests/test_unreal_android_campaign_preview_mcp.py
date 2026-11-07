"""Opt-in real MCP preview/export cycle with prepared fixtures and no ADB dependency."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time

import pytest
from cyshaderforge.project import ROOT, write_json


@pytest.mark.skipif(
    not os.getenv('CYSF_CAMPAIGN_PREVIEW_ROWS'), reason='Explicit prepared row file required; no device execution'
)
def test_prepared_campaign_preview_mcp_export_cleanup(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.unreal_android_campaign import items_from_file

    rows = items_from_file(os.environ['CYSF_CAMPAIGN_PREVIEW_ROWS'])
    assert all(not row.get('validation_id') for row in rows)

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env={
                **os.environ,
                'CYSF_ADB': str(tmp_path / 'missing-adb.exe'),
                'CYSF_MEMORY_DIR': str(tmp_path / 'memory'),
            },
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()

                async def call(op, parameters):
                    response = await client.call_tool('op_' + op, {'parameters': parameters})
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

                created = await call('unreal_android_campaign_create', {'items': rows})
                root = Path(created['directory'])
                preview = await call('unreal_android_campaign_preview', {'campaign': str(root), 'max_items': 2})
                assert preview['selected_count'] == 2 and preview['deferred_count'] == len(rows) - 2
                assert preview['processes'] == 6 and preview['planned_readbacks'] == 78
                assert preview['inputs_verified'] and not preview['device_checked']
                inspected = await call('unreal_android_campaign_inspect', {'campaign': str(root)})
                assert inspected['campaign'] == created['campaign'] and inspected['counts'] == {'pending': len(rows)}
                await call(
                    'unreal_android_campaign_export', {'campaign': str(root), 'destination': str(tmp_path / 'export')}
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not root.exists()
                reopened = await call('unreal_android_campaign_preview', {'campaign': str(tmp_path / 'export')})
                assert (
                    reopened['selected_count'] == 6
                    and reopened['processes'] == 20
                    and reopened['planned_readbacks'] == 284
                )
                assert reopened['state_sha256'] == preview['state_sha256']
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'real_mcp': True,
                        'no_adb_dependency': True,
                        'no_ledger_mutation': True,
                        'export_cleanup_reopen': True,
                        'preview': reopened,
                        'new_device_trials': 0,
                    },
                )

    asyncio.run(exercise())
