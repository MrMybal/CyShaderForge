"""Opt-in real-project UI replay through stdio CyToolsCore MCP, export and resume."""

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
    os.getenv('CYSF_UNREAL_TEST') != '1' or not os.getenv('CYSF_UI_SCENE_FIXTURE'),
    reason='A compiled real UI project trial is required',
)
def test_ui_mcp_partial_export_cleanup_resume(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.unreal_scene_suite import inspect

    fixture = Path(os.environ['CYSF_UI_SCENE_FIXTURE']).resolve()
    compiled = json.loads((fixture / 'compiled.json').read_text())
    scene = Path(os.environ['CYSF_UI_SCENE'])
    value = unreal_scene.load(scene)
    assert value['rendering']['capture_source'] == 'ui_material'
    native = {
        'engine_root': os.environ['CYSF_UE_ENGINE'],
        'host_project': os.environ['CYSF_UE_HOST'],
        'worker_timeout': 600,
    }
    adapter = int(os.getenv('CYSF_UI_ADAPTER', '0'))
    backend = compiled.get('backend', 'd3d12')
    fixtures = [compiled]
    if os.getenv('CYSF_UI_SCENE_SECOND_FIXTURE'):
        second = json.loads((Path(os.environ['CYSF_UI_SCENE_SECOND_FIXTURE']) / 'compiled.json').read_text())
        assert second.get('backend', 'd3d12') == backend
        fixtures.append(second)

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

                async def call(operation, parameters):
                    response = await client.call_tool('op_' + operation, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 900
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.2)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                rows = []
                for fixture in fixtures:
                    variants = fixture['variants']
                    rows.extend(
                        {
                            'id': (fixture.get('stage', 'pixel') + '-' if len(fixtures) > 1 else '') + role,
                            'experiment': fixture['experiment'],
                            'scene': str(scene),
                            'variant': variants[role],
                            'probe_variant': variants['probe'],
                        }
                        for role in ('correct', 'incorrect')
                    )
                created = await call(
                    'unreal_scene_suite_create', {'items': rows, 'backend': backend, 'adapter': adapter}
                )
                first = await call('unreal_scene_suite_run', {'suite': created['directory'], **native, 'max_items': 1})
                assert first['counts'] == {'passed': 1, 'pending': len(rows) - 1}
                await call(
                    'unreal_scene_suite_export',
                    {'suite': created['directory'], 'destination': str(tmp_path / 'partial-export')},
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not Path(created['directory']).exists()
                complete = await call('unreal_scene_suite_run', {'suite': str(tmp_path / 'partial-export'), **native})
                assert (
                    complete['counts'] == {'passed': len(fixtures), 'rejected_outputs': len(fixtures)}
                    and complete['finished']
                )
                await call(
                    'unreal_scene_suite_export',
                    {'suite': str(tmp_path / 'partial-export'), 'destination': str(tmp_path / 'export')},
                )
                await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert not (await client.call_tool('cy_finish_task', {})).isError
        checked = inspect(tmp_path / 'export')
        assert checked['finished']
        receipts = []
        for row, state in zip(checked['plan']['items'], checked['suite']['items']):
            report = unreal.report(tmp_path / 'export' / row['experiment'])
            node = next(n for n in report['variants'] if n['id'] == row['variant'])
            record = next(
                r for r in node['result']['host_validations'] if r['id'] == state['attempts'][-1]['validation_id']
            )
            assert record['receipt']['ui_profile'] == unreal_scene.ui_profile(value)
            assert record['receipt']['backend'] == ('D3D12' if backend == 'd3d12' else 'Vulkan')
            assert record['assessment']['stable'] and record['assessment']['shader_exercised']
            receipts.append(record['receipt'])
        for case in value['cases']:
            references = []
            for row, state in zip(checked['plan']['items'], checked['suite']['items']):
                data = unreal.report(tmp_path / 'export' / row['experiment'])
                node = next(n for n in data['variants'] if n['id'] == row['variant'])
                record = next(
                    r for r in node['result']['host_validations'] if r['id'] == state['attempts'][-1]['validation_id']
                )
                output = next(
                    r for r in record['receipt']['outputs'] if r['phase'] == 'baseline' and r['id'] == case['id']
                )
                references.append(unreal_scene._pixels(Path(record['directory']), output, case))
            for actual in references[1:]:
                assert not unreal_scene.difference(references[0], actual, value['comparison'])['failed_channels']
        for file, sha in json.loads((tmp_path / 'export/checksums.json').read_text()).items():
            assert digest(tmp_path / 'export' / file) == sha
        write_json(
            tmp_path / 'qualification.json',
            {
                'real_mcp': True,
                'counts': checked['counts'],
                'hardware': receipts[0]['hardware'],
                'backend': backend,
                'stage': compiled.get('stage', 'pixel') if len(fixtures) == 1 else 'mixed_pixel_vertex',
                'cases': len(value['cases']),
                'readbacks': sum(len(r['outputs']) for r in receipts),
                'partial_export_cleanup_resume': True,
                'benchmarked': False,
                'gain_claim': None,
            },
        )

    asyncio.run(exercise())
