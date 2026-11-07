"""Real MCP scene lifecycle on the AMD iGPU; no performance measurements."""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import pytest
from cyshaderforge import unreal
from cyshaderforge.project import ROOT, digest, write_json


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor/GPU test')
def test_mcp_scene_export_cleanup_resume_and_shader_coverage(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 180,
    }
    hardware = {'backend': 'd3d12', 'adapter': 1}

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

                async def call(op, p, *, failure=False):
                    response = await client.call_tool('op_' + op, {'parameters': p})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 240
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    if failure:
                        assert job['state'] == 'Failed', job
                        return job
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                fixture = await call('unreal_scene_fixture', {**native, **hardware})
                saved = await call(
                    'unreal_scene_export', {'scene': fixture['scene'], 'destination': str(tmp_path / 'scene-export')}
                )
                assert saved['index'] and Path(saved['scene']).is_file()
                captured = await call(
                    'unreal_capture',
                    {
                        'kind': 'debug_dump',
                        'source': saved['index'],
                        'shader_type': 'TBasePassPSFNoLightMapPolicy',
                        'vertex_factory': 'FLocalVertexFactory',
                        'permutation': 0,
                        **native,
                    },
                )
                imported = await call('unreal_import', {'capture': captured['directory']})
                experiment = imported['experiment']
                prepared = await call('unreal_prepare', {'experiment': experiment, 'scene': saved['scene']})
                assert prepared['prompt']['selection']['family'] == 'mesh_material'
                assert prepared['prompt']['scene_context']['description']['assets']
                code = prepared['prompt']['source']
                good = await call(
                    'unreal_propose',
                    {'experiment': experiment, 'code': code + '\n// MCP equivalent scene control\n', **native},
                )
                wrong, count = re.subn(
                    r'(PixelMaterialInputs.EmissiveColor\s*=\s*)([^;]+);', r'\1(\2) + float3(4,0,0);', code
                )
                assert count == 1
                probe = await call('unreal_propose', {'experiment': experiment, 'code': wrong, **native})
                common = {
                    **native,
                    **hardware,
                    'experiment': experiment,
                    'probe_variant': probe['variant'],
                    'scene': saved['scene'],
                }
                valid = await call('unreal_scene_validate', {**common, 'variant': good['variant']})
                assert valid['passed'] and valid['validation']['receipt']['hardware']['vendor_id'] == 4098
                assert len(valid['validation']['receipt']['outputs']) == 15 and all(
                    c['shader_exercised'] for c in valid['validation']['assessment']['cases']
                )
                await call('unreal_export', {'experiment': experiment, 'destination': str(tmp_path / 'pending-export')})
                cleanup = await client.call_tool('cy_finish_task', {})
                assert not cleanup.isError
                write_json(tmp_path / 'finish-first.json', cleanup.structuredContent)
                assert not Path(fixture['directory']).exists() and not Path(experiment).exists()
                shutil.copytree(tmp_path / 'pending-export/experiment', tmp_path / 'resumed')
                experiment = str(tmp_path / 'resumed')
                unreal.report(experiment)
                bad = await call(
                    'unreal_propose',
                    {'experiment': experiment, 'code': wrong + '\n// wrong resumed candidate\n', **native},
                )
                rejected = await call(
                    'unreal_scene_validate', {**common, 'experiment': experiment, 'variant': bad['variant']}
                )
                assert not rejected['passed'] and rejected['validation']['state'] == 'rejected_outputs'
                assert rejected['validation']['receipt']['hardware']['vendor_id'] == 4098
                # The stock installed host must fail before activating any project override.
                preflight = await call(
                    'unreal_override_install', {'package': str(tmp_path / 'pending-export'), **native}, failure=True
                )
                assert 'compiled RenderCore hooks' in preflight['error']['message']
                write_json(tmp_path / 'override-preflight.json', preflight['error'])
                await call(
                    'unreal_export', {'experiment': experiment, 'destination': str(tmp_path / 'completed-export')}
                )
                await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                cleanup = await client.call_tool('cy_finish_task', {})
                assert not cleanup.isError
                write_json(tmp_path / 'finish-second.json', cleanup.structuredContent)
        result = unreal.report(tmp_path / 'completed-export/experiment')
        records = [r for n in result['variants'] for r in n['result'].get('host_validations', [])]
        assert sorted(r['state'] for r in records) == ['passed', 'rejected_outputs']
        for package in ('pending-export', 'completed-export', 'scene-export'):
            root = tmp_path / package
            for name, sha in json.loads((root / 'checksums.json').read_text()).items():
                assert digest(root / name) == sha

    asyncio.run(exercise())
