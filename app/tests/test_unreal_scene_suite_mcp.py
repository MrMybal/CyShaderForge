"""Opt-in actual MCP suite lifecycle; requires an already qualified scene experiment."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time
import pytest
from cyshaderforge import unreal, unreal_scene
from cyshaderforge.project import ROOT, digest, write_json


@pytest.mark.unreal
@pytest.mark.skipif(
    os.getenv('CYSF_UNREAL_TEST') != '1' or not os.getenv('CYSF_SCENE_SUITE_FIXTURE'),
    reason='Explicit Unreal engine/GPU and scene experiment required',
)
def test_real_mcp_suite_partial_export_cleanup_resume(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    fixture = Path(os.environ['CYSF_SCENE_SUITE_FIXTURE']).resolve()
    source = unreal.report(fixture)
    good = next(
        node
        for node in source['variants']
        if any(
            r['state'] == 'passed' and r['workload_id'] == unreal_scene.WORKLOAD
            for r in node['result'].get('host_validations', [])
        )
    )
    bad = next(
        node
        for node in source['variants']
        if any(
            r['state'] == 'rejected_outputs' and r['workload_id'] == unreal_scene.WORKLOAD
            for r in node['result'].get('host_validations', [])
        )
    )
    record = next(
        r
        for r in good['result']['host_validations']
        if r['state'] == 'passed' and r['workload_id'] == unreal_scene.WORKLOAD
    )
    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': os.getenv('CYSF_UE_HOST', str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject')),
        'worker_timeout': 180,
    }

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

                async def call(op, parameters):
                    response = await client.call_tool('op_' + op, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 360
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                fresh = await call('unreal_scene_fixture', {**native, 'backend': 'd3d12', 'adapter': 1})
                scene = Path(fresh['scene'])
                away = unreal_scene.snapshot(scene, tmp_path / 'away-scene')
                value = json.loads(away.read_text())
                value['cases'] = [{**value['cases'][0], 'id': 'away', 'rotation': [0, 0, 0]}]
                write_json(away, value)
                items = [
                    {
                        'id': key,
                        'experiment': str(fixture),
                        'scene': str(selected_scene),
                        'variant': node['id'],
                        'probe_variant': record['probe_variant'],
                    }
                    for key, node, selected_scene in (
                        ('correct', good, scene),
                        ('incorrect', bad, scene),
                        ('uncovered', good, away),
                    )
                ]
                created = await call('unreal_scene_suite_create', {'items': items, 'backend': 'd3d12', 'adapter': 1})
                original = Path(created['directory'])
                first = await call('unreal_scene_suite_run', {'suite': str(original), **native, 'max_items': 1})
                write_json(tmp_path / 'first-result.json', first)
                assert first['counts'] == {'passed': 1, 'pending': 2}
                await call(
                    'unreal_scene_suite_export',
                    {'suite': str(original), 'destination': str(tmp_path / 'pending-export')},
                )
                cleanup = await client.call_tool('cy_finish_task', {})
                assert not cleanup.isError
                assert not original.exists()
                complete = await call('unreal_scene_suite_run', {'suite': str(tmp_path / 'pending-export'), **native})
                assert (
                    complete['counts'] == {'passed': 1, 'rejected_outputs': 1, 'inconclusive': 1}
                    and complete['finished']
                )
                assert len(complete['configurations']) == 1
                assert [len(row['attempts']) for row in complete['suite']['items']] == [1, 1, 1]
                await call(
                    'unreal_scene_suite_export',
                    {'suite': str(tmp_path / 'pending-export'), 'destination': str(tmp_path / 'completed-export')},
                )
                await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert not (await client.call_tool('cy_finish_task', {})).isError
        from cyshaderforge.unreal_scene_suite import inspect

        checked = inspect(tmp_path / 'completed-export')
        assert checked['finished']
        fresh_records = []
        for row, item in zip(checked['plan']['items'], checked['suite']['items']):
            data = unreal.report(tmp_path / 'completed-export' / row['experiment'])
            node = next(n for n in data['variants'] if n['id'] == row['variant'])
            retained = next(
                r for r in node['result']['host_validations'] if r['id'] == item['attempts'][-1]['validation_id']
            )
            assert retained['receipt']['hardware']['vendor_id'] == 4098
            fresh_records.append(retained)
        assert sum(len(r['receipt']['outputs']) for r in fresh_records) == 35
        assert not (tmp_path / 'pending-export/checksums.json').exists()
        assert list((tmp_path / 'pending-export/export-receipts').glob('*.json'))
        for name in ('completed-export',):
            root = tmp_path / name
            for file, sha in json.loads((root / 'checksums.json').read_text()).items():
                assert digest(root / file) == sha
        write_json(
            tmp_path / 'qualification.json',
            {
                'real_mcp': True,
                'backend': 'D3D12',
                'hardware': fresh_records[0]['receipt']['hardware'],
                'states': checked['counts'],
                'readbacks': 35,
                'partial_export_cleanup_resume': True,
                'benchmarked': False,
                'gain_claim': None,
            },
        )

    asyncio.run(exercise())
