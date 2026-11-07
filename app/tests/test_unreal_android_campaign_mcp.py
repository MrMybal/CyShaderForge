"""Opt-in actual MCP lifecycle using retained physical proofs; never launches ADB trials."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time

import pytest
from cyshaderforge.project import ROOT, digest, write_json


@pytest.mark.skipif(
    not os.getenv('CYSF_ANDROID_CAMPAIGN_FIXTURES') or not os.getenv('CYSF_UNREAL_ANDROID_APK'),
    reason='Explicit retained Android qualifications and matching APK required; no new GPU trial',
)
def test_retained_physical_campaign_mcp_export_cleanup_reopen(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from cyshaderforge.unreal_android_campaign import inspect

    rows = []
    for index, name in enumerate(json.loads(os.environ['CYSF_ANDROID_CAMPAIGN_FIXTURES'])):
        folder = Path(name).resolve()
        for role in ('correct', 'incorrect'):
            source = json.loads((folder / (role + '.json')).read_text(encoding='utf8'))
            record = source['validation']
            experiment = Path(source['experiment'])
            request = json.loads((experiment / record['directory'] / 'request.json').read_text(encoding='utf8'))
            rows.append(
                {
                    'id': str(index) + '-' + request['stage'] + '-' + role,
                    'experiment': str(experiment),
                    'variant': source['variant'],
                    'probe_variant': request['probe']['variant'],
                    'apk': str(Path(os.environ['CYSF_UNREAL_ANDROID_APK']).resolve()),
                    'map': request['map'],
                    'material': request['material'],
                    'xr': request['xr'],
                    'channel_tolerance': request['channel_tolerance'],
                    'probe_min_pixels': request['probe_min_pixels'],
                    'validation_id': record['id'],
                    **({'scene_plan': request['scene_plan']} if request.get('scene_plan') else {}),
                }
            )
    compute_fixture = os.getenv('CYSF_ANDROID_CAMPAIGN_COMPUTE_FIXTURE')
    if compute_fixture:
        from cyshaderforge import unreal

        folder = Path(compute_fixture).resolve()
        data = unreal.report(folder / 'export/experiment')
        qualification = json.loads((folder / 'qualification.json').read_text(encoding='utf8'))
        apks = {
            role: json.loads((folder / (role + '-apk/package.json')).read_text(encoding='utf-8-sig'))['apk']
            for role in ('original', 'correct', 'incorrect')
        }
        for role in ('correct', 'incorrect'):
            vid = qualification[role + '_variant']
            node = next(n for n in data['variants'] if n['id'] == vid)
            record = node['result']['android_validations'][-1]
            rows.append(
                {
                    'id': 'global-' + role,
                    'kind': 'global_compute',
                    'experiment': str(folder / 'export/experiment'),
                    'variant': vid,
                    'baseline_apk': apks['original'],
                    'candidate_apk': apks[role],
                    'validation_id': record['id'],
                }
            )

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
                original = Path(created['directory'])
                assert original.is_relative_to(tmp_path / 'runtime') and created['finished']
                expected = {'passed': len(rows) // 2, 'rejected_outputs': len(rows) // 2}
                assert created['counts'] == expected
                # Deliberately impossible selector: terminal rows must never initialize a device worker.
                complete = await call(
                    'unreal_android_campaign_run',
                    {'campaign': str(original), 'android_device': 'CYSF_NO_DEVICE_OFFLINE'},
                )
                assert complete['counts'] == expected and complete['campaign'] == created['campaign']
                checked = await call('unreal_android_campaign_inspect', {'campaign': str(original)})
                assert checked['campaign'] == created['campaign']
                await call(
                    'unreal_android_campaign_export',
                    {'campaign': str(original), 'destination': str(tmp_path / 'export')},
                )
                await call('memory_export', {'destination': str(tmp_path / 'dataset')})
                assert not (await client.call_tool('cy_finish_task', {})).isError
                assert not original.exists()
                reopened = await call('unreal_android_campaign_inspect', {'campaign': str(tmp_path / 'export')})
                assert reopened['counts'] == expected
                assert all(
                    i['attempts'][0]['origin'] == 'retained' and len(i['attempts']) == 1
                    for i in reopened['campaign']['items']
                )
                assert not (await client.call_tool('cy_finish_task', {})).isError
        final = inspect(tmp_path / 'export')
        expected_apks = 4 if compute_fixture else 1
        assert len(list((tmp_path / 'export/apks').glob('*.apk'))) == expected_apks
        for name, sha in json.loads((tmp_path / 'export/checksums.json').read_text(encoding='utf8')).items():
            assert digest(tmp_path / 'export' / name) == sha
        dataset = json.loads((tmp_path / 'dataset/manifest.json').read_text(encoding='utf8'))
        assert dataset['examples'] == len(rows)
        assert dataset['outcomes'] == {'validated_only': len(rows) // 2, 'rejected_host_validation': len(rows) // 2}
        memory = json.loads((tmp_path / 'memory/memory.json').read_text(encoding='utf8'))
        assert all(p['statistics']['wins'] == 0 for p in memory['patterns'].values())
        write_json(
            tmp_path / 'qualification.json',
            {
                'real_mcp': True,
                'retained_physical_evidence': True,
                'new_device_trials': 0,
                'counts': final['counts'],
                'rows': len(rows),
                'portable_apks': expected_apks,
                'export_cleanup_reopen': True,
                'workloads': sorted({row.get('kind', 'material_scene') for row in rows}),
                'memory_outcomes': dataset['outcomes'],
                'memory_wins': 0,
                'configurations': final['configurations'],
                'benchmarked': False,
                'gain_claim': None,
            },
        )

    asyncio.run(exercise())
