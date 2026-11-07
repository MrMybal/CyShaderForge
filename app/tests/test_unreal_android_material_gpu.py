"""Opt-in actual MCP / cooked mobile Material / Quest contribution and export cycle."""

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
        os.getenv('CYSF_UNREAL_ANDROID_MATERIAL_TEST') != '1',
        reason='Explicit cooked Material / Quest qualification required',
    ),
]


def test_mobile_material_mcp_validate_export_cleanup_resume(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge import unreal
    from cyshaderforge.history import History

    qualified = Path(os.environ['CYSF_UNREAL_ANDROID_MATERIAL_QUALIFICATION']).resolve()
    source = json.loads((qualified / 'correct.json').read_text(encoding='utf8'))
    record = source['validation']
    experiment = Path(source['experiment'])
    request = json.loads((experiment / record['directory'] / 'request.json').read_text())
    with History(experiment, writable=False) as history:
        good = (history.source_dir(source['variant']) / 'source.hlsl').read_text(encoding='utf8')
        probe = (history.source_dir(request['probe']['variant']) / 'source.hlsl').read_text(encoding='utf8')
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
                    deadline = time.monotonic() + 600
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                root = (await call('unreal_import', {'capture': str(experiment / 'capture')}))['experiment']
                candidate = await call(
                    'unreal_propose',
                    {**native, 'experiment': root, 'code': good, 'changes': 'MCP controlled correct mobile Material'},
                )
                control = await call(
                    'unreal_propose',
                    {**native, 'experiment': root, 'code': probe, 'changes': 'MCP visible mobile Material probe'},
                )
                result = await call(
                    'unreal_android_scene_validate',
                    {
                        'experiment': root,
                        'variant': candidate['variant'],
                        'probe_variant': control['variant'],
                        'apk': str(Path(os.environ['CYSF_UNREAL_ANDROID_APK']).resolve()),
                        'map': request['map'],
                        'material': request['material'],
                        'android_device': os.getenv('CYSF_ANDROID_DEVICE', ''),
                        'worker_timeout': 180,
                        **({'scene_plan': request['scene_plan']} if request.get('scene_plan') else {}),
                    },
                )
                assert result['passed'] and result['validation']['assessment']['shader_exercised']
                if any('temporal_frame_index' in c for c in request.get('scene_plan', {}).get('cases', [])):
                    assert [c.get('temporal_frame_index') for c in result['validation']['assessment']['cases']] == [
                        c.get('temporal_frame_index') for c in request['scene_plan']['cases']
                    ]
                prompt = await call('unreal_prepare', {'experiment': root})
                assert prompt['prompt']['android_scene_feedback'][-1]['state'] == 'passed'
                memory = await call('memory_record', {'experiment': root, 'variant': candidate['variant']})
                assert memory['outcome'] == 'validated_only' and memory['pattern']['statistics']['wins'] == 0
                if request.get('scene_plan'):
                    assert result['validation']['assessment']['scene_plan'] == request['scene_plan']
                    assert any(
                        c['context']['environment'].get('scene_context')
                        == result['validation']['assessment']['scene_context']
                        for c in memory['pattern']['configurations'].values()
                    )
                    if request['scene_plan'].get('rendering'):
                        rendering = result['validation']['assessment']['rendering_configuration']
                        assert all(rendering[k] == v for k, v in request['scene_plan']['rendering'].items())
                        assert rendering['persistent_view_state'] is True
                        assert rendering['capture_show_flags'] == dict.fromkeys(
                            ('anti_aliasing', 'temporal_aa', 'motion_blur', 'eye_adaptation'), False
                        )
                exported = await call('unreal_export', {'experiment': root, 'destination': str(tmp_path / 'export')})
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not Path(root).exists()
                retained = unreal.report(Path(exported['directory']) / 'experiment')
                node = next(v for v in retained['variants'] if v['id'] == candidate['variant'])
                assert node['result']['android_scene_validations'][-1]['assessment']['shader_exercised']
                assert node['result']['android_scene_validations'][-1]['assessment'].get(
                    'rendering_configuration'
                ) == result['validation']['assessment'].get('rendering_configuration')
                assert (
                    node['result']['android_scene_validations'][-1]['assessment']['cases']
                    == result['validation']['assessment']['cases']
                )
                await call('unreal_inspect', {'experiment': str(tmp_path / 'export/experiment')})
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'real_mcp': True,
                        'material_contribution': True,
                        'export_cleanup_resume': True,
                        'memory_outcome': memory['outcome'],
                        'gain_claim': None,
                    },
                )

    asyncio.run(exercise())
