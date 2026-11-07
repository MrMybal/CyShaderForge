"""Real textured Material MCP lifecycle, resource snapshots, readbacks and export."""

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import pytest
from cyshaderforge import unreal, unreal_jobs, unreal_material_mips as texture
from cyshaderforge.project import ROOT, digest, write_json


@pytest.mark.unreal
@pytest.mark.skipif(os.getenv('CYSF_UNREAL_TEST') != '1', reason='Explicit installed Unreal editor/GPU test')
def test_mcp_mip_material_dependencies_cleanup_resume_and_validation(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    native = {
        'engine_root': os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'),
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': 180,
    }
    hardware = {'backend': 'd3d12', 'adapter': 1}
    suite = texture.validate(
        {
            'schemaVersion': 1,
            'oracle': texture.ORACLE,
            'cases': [
                texture.DEFAULT['cases'][0],
                texture.DEFAULT['cases'][1],
                {
                    'id': 'custom_b',
                    'texture': 'b',
                    'uv_scale': [1.5, 0.5],
                    'uv_offset': [-0.125, 0.25],
                    'gain': 0.75,
                    'lod': 2,
                },
            ],
        }
    )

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

                async def call(operation, p):
                    result = await client.call_tool('op_' + operation, {'parameters': p})
                    assert not result.isError, result
                    job = result.structuredContent['result']
                    deadline = time.monotonic() + 240
                    while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                        assert time.monotonic() < deadline
                        await asyncio.sleep(0.1)
                        job = (await client.call_tool('cy_get_job', {'jobId': job['jobId']})).structuredContent[
                            'result'
                        ]
                    assert job['state'] == 'Completed', job.get('error')
                    return job['outputs']

                fixture = await call(
                    'unreal_capture',
                    {'kind': 'material_mips_fixture', 'material_texture_inputs': suite, **native, **hardware},
                )
                assert (
                    not fixture['metadata']['outputs_validated']
                    and len(fixture['metadata']['material_context']['dependencies']) == 2
                )
                index = str(Path(fixture['directory']) / 'material-capture.json')
                jobs = await call('unreal_jobs', {'source': index, 'shader_type': texture.SHADER, 'permutation': 0})
                assert jobs['total'] == 1
                batch = await call('unreal_batch_create', {'source': index, 'job_ids': [jobs['jobs'][0]['id']]})
                await call(
                    'unreal_batch_export',
                    {'batch': batch['directory'], 'destination': str(tmp_path / 'pending-export')},
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError
                write_json(tmp_path / 'finish-pending.json', finished.structuredContent)
                assert not Path(fixture['directory']).exists() and not Path(batch['directory']).exists()
                shutil.copytree(tmp_path / 'pending-export', tmp_path / 'resumed')
                done = await call('unreal_batch_run', {'batch': str(tmp_path / 'resumed'), **native})
                assert done['counts'] == {'compiled': 1}
                experiment = tmp_path / 'resumed' / done['batch']['jobs'][0]['attempts'][-1]['experiment']
                prepared = await call('unreal_prepare', {'experiment': str(experiment)})
                assert prepared['prompt']['host_workload']['id'] == texture.WORKLOAD
                assert prepared['prompt']['material_context']['input_suite'] == suite
                assert len(prepared['prompt']['material_resource_inputs']) == 2
                resources = texture.resources(experiment / 'capture', prepared['prompt']['material_context'])
                assert set(resources) == {'a', 'b'}
                code = prepared['prompt']['source']
                good = await call(
                    'unreal_propose',
                    {'experiment': str(experiment), 'code': code + '\n// MCP textured equivalent control\n', **native},
                )
                valid = await call(
                    'unreal_validate', {'experiment': str(experiment), 'variant': good['variant'], **native, **hardware}
                )
                assert valid['passed'] and valid['validation']['receipt']['hardware']['vendor_id'] == 4098
                assert len(valid['validation']['receipt']['cases']) == 15
                wrong, count = re.subn(
                    r'return Tex\.SampleLevel\(Sampler, UV, Mip\);', 'return Tex.SampleLevel(Sampler, UV, 0.0f);', code
                )
                assert count == 1
                bad = await call('unreal_propose', {'experiment': str(experiment), 'code': wrong, **native})
                rejected = await call(
                    'unreal_validate', {'experiment': str(experiment), 'variant': bad['variant'], **native, **hardware}
                )
                assert not rejected['passed'] and rejected['validation']['state'] == 'rejected_outputs'
                cases = rejected['validation']['receipt']['cases']
                assert all(c['passed'] for c in cases if c['input_id'] == 'base')
                assert all(any(not c['passed'] for c in cases if c['input_id'] == key) for key in ('mip1', 'custom_b'))
                await call(
                    'unreal_export', {'experiment': str(experiment), 'destination': str(tmp_path / 'experiment-export')}
                )
                await call(
                    'unreal_batch_export',
                    {'batch': str(tmp_path / 'resumed'), 'destination': str(tmp_path / 'completed-export')},
                )
                dataset = await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert dataset['manifest']['outcomes'] == {
                    'compile_only': 2,
                    'validated_only': 1,
                    'rejected_host_validation': 1,
                }
                write_json(
                    tmp_path / 'qualification.json',
                    {
                        'workload': texture.WORKLOAD,
                        'input_suite': suite,
                        'requested_adapter': 1,
                        'good_passed': True,
                        'wrong_rejected': True,
                        'hardware': valid['validation']['receipt']['hardware'],
                        'resource_count': 2,
                        'incorrect_transformation': 'force explicit mip zero',
                        'memory_labels': dataset['manifest']['outcomes'],
                    },
                )
                finished = await client.call_tool('cy_finish_task', {})
                assert not finished.isError
                write_json(tmp_path / 'finish-final.json', finished.structuredContent)

    asyncio.run(exercise())
    assert unreal_jobs.inspect(tmp_path / 'pending-export')['counts'] == {'pending': 1}
    assert unreal_jobs.inspect(tmp_path / 'completed-export')['counts'] == {'compiled': 1}
    report = unreal.report(tmp_path / 'experiment-export/experiment')
    assert len(report['capture']['material_context']['dependencies']) == 2
    assert report['variants'][-1]['result']['host_validations'][-1]['state'] == 'rejected_outputs'
    dataset = next((tmp_path / 'dataset').glob('*.jsonl'))
    for line in dataset.read_text().splitlines():
        row = json.loads(line)
        assert len(row['capture']['material_context']['dependencies']) == len(row['resource_inputs']) == 2
        assert all(
            hashlib.sha256(base64.b64decode(r['texels_base64'], validate=True)).hexdigest() == r['texels_sha256']
            for r in row['resource_inputs']
        )
        assert all(
            len(base64.b64decode(r['texels_base64'])) == sum(m['width'] * m['height'] * 8 for m in r['mip_layout'])
            for r in row['resource_inputs']
        )
    for root in (tmp_path / 'pending-export', tmp_path / 'completed-export', tmp_path / 'experiment-export'):
        assert all(digest(root / p) == sha for p, sha in json.loads((root / 'checksums.json').read_text()).items())
