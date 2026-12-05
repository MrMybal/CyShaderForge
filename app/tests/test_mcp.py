import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import time
import pytest
from cyshaderforge.project import ROOT, write_json


def test_real_mcp_stdio_catalogue(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env=dict(os.environ),
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                assert initialized.serverInfo.name == 'CyShaderForge'
                catalog = await session.list_tools()
                names = {t.name for t in catalog.tools}
                assert {
                    'op_run',
                    'op_compile',
                    'op_capabilities',
                    'op_prepare',
                    'op_propose',
                    'op_export',
                    'op_unreal_android_run',
                    'op_unreal_android_package',
                    'op_unreal_android_validate',
                    'op_unreal_android_scene_validate',
                    'op_unreal_android_campaign_create',
                    'op_unreal_android_campaign_run',
                    'op_unreal_android_campaign_inspect',
                    'op_unreal_android_campaign_export',
                    'op_unreal_android_campaign_preview',
                    'cy_cancel_job',
                    'cy_finish_task',
                } <= names
                result = await session.call_tool('cy_describe', {})
                assert not result.isError

    asyncio.run(exercise())


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real GPU test')
@pytest.mark.parametrize(
    'workload', ['compute', 'raster', 'mesh', 'descriptors', 'sequence', 'ray-query', 'ray-pipeline', 'ray-scene']
)
def test_mcp_agent_cycle_and_export_before_task_cleanup(tmp_path, workload):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    demo = tmp_path / 'project'
    shutil.copytree(ROOT / 'app/demo', demo)
    file = (
        demo / 'project.cysf.json'
        if workload == 'compute'
        else demo
        / f"{'mesh/mesh' if workload == 'mesh' else 'graphics/pixel'}/project.{os.getenv('CYSF_TEST_BACKEND', 'd3d12')}.cysf.json"
    )
    if workload in ('descriptors', 'sequence', 'ray-query'):
        folder = {'descriptors': 'descriptor-buffers', 'sequence': 'sequence-buffer', 'ray-query': 'ray-query'}[
            workload
        ]
        file = demo / f"advanced/{folder}/project.{os.getenv('CYSF_TEST_BACKEND', 'd3d12')}.cysf.json"
    if workload == 'ray-pipeline':
        file = demo / f"ray-pipelines/intersection/project.{os.getenv('CYSF_TEST_BACKEND', 'd3d12')}.cysf.json"
    if workload == 'ray-scene':
        file = demo / f"ray-scenes/record-data/project.{os.getenv('CYSF_TEST_BACKEND', 'd3d12')}.cysf.json"
    project = json.loads(file.read_text(encoding='utf8'))
    project['backend'] = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    case = 'prime' if workload == 'compute' else 'normal' if workload == 'mesh' else 'frame'
    if workload in ('descriptors', 'sequence', 'ray-query', 'ray-pipeline', 'ray-scene'):
        case = project['benchmark']['cases'][0]
    project['tests'] = [c for c in project['tests'] if c['id'] == case]
    project['benchmark'].update(cases=[case], warmup=2, repetitions=5, rounds=2)
    write_json(file, project)
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    debug = os.getenv('CYSF_EXTENDED_DEBUG') == '1'
    layer_env = {
        k: os.environ[k]
        for k in (
            'VK_LAYER_PATH',
            'VK_LAYER_ENABLES',
            'VK_LAYER_DISABLES',
            'VK_INSTANCE_LAYERS',
            'VK_LOADER_LAYERS_ENABLE',
            'VK_LOADER_LAYERS_DISABLE',
        )
        if k in os.environ
    }

    async def exercise():
        server = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / 'app/tool.py'), '--data-dir', str(tmp_path / 'runtime'), 'mcp'],
            cwd=str(ROOT),
            env={**os.environ, **layer_env},
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def invoke(name, parameters):
                    response = await session.call_tool('op_' + name, {'parameters': parameters})
                    assert not response.isError, response
                    job = response.structuredContent['result']
                    deadline = time.monotonic() + 180
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.05)
                        response = await session.call_tool('cy_get_job', {'jobId': job['jobId']})
                        assert not response.isError, response
                        job = response.structuredContent['result']
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                original = await invoke('run', {'project': str(file), 'adapter': adapter, 'debug': debug})
                root = original['experiment']
                context = await invoke('prepare', {'experiment': root, 'strategy': 'loop_unroll'})
                assert context['prompt']['source']
                if workload in ('compute', 'raster', 'mesh', 'sequence', 'ray-pipeline', 'ray-scene'):
                    assert context['prompt']['dependencies']
                source = demo / 'variants/unrolled.hlsl' if workload == 'compute' else file.parent / 'correct.hlsl'
                proposal = await invoke(
                    'propose',
                    {
                        'experiment': root,
                        'parent': context['parent'],
                        'code': source.read_text(),
                        'adapter': adapter,
                        'debug': debug,
                        'provider': 'MCP-fixture',
                        'model': 'none',
                    },
                )
                assert proposal['report']['variants'][-1]['status'].startswith('valid_')
                destination = tmp_path / 'exported'
                await invoke(
                    'export', {'experiment': root, 'variant': proposal['variant'], 'destination': str(destination)}
                )
                response = await session.call_tool('cy_finish_task', {})
                assert not response.isError, response
                assert not Path(root).exists()
                assert (destination / 'experiment/history.sqlite3').exists()
                assert (destination / ('shader.spv' if project['backend'] == 'vulkan' else 'shader.dxil')).exists()
                from cyshaderforge.history import History, VALID

                with History(destination / 'experiment', writable=False) as saved:
                    for variant in saved.variants():
                        if variant['status'] in VALID:
                            compiled = variant['result']['compilation']
                            assert Path(compiled['artifact']).is_file()
                            assert Path(compiled['artifact']).is_relative_to(destination)
                            for linked in compiled.get('pipeline', {}).get('stages', {}).values():
                                assert Path(linked['artifact']).is_file() and Path(linked['artifact']).is_relative_to(
                                    destination
                                )

    asyncio.run(exercise())
