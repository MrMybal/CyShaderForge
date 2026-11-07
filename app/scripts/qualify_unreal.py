"""Real UE 5.5 compile conformance across shader families, VFs and permutations. No gain tests."""

import argparse
import json
from pathlib import Path
import time
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge import unreal


def qualify(engine, host, surface, postprocess, destination):
    if destination.exists():
        raise ValueError('Choose a new qualification directory')
    destination.mkdir(parents=True)
    with create_runtime(destination / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('Unreal integration qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, parameters):
            job = runtime.submit(actor, session, op, parameters)
            deadline = time.monotonic() + 600
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                if time.monotonic() > deadline:
                    runtime.cancel(actor, job['jobId'])
                    raise TimeoutError(op)
                time.sleep(0.05)
                job = runtime.get_job(actor, job['jobId'])
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        native = {'engine_root': str(engine), 'host_project': str(host), 'worker_timeout': 600}
        cases = [
            ('global', {'kind': 'global', 'shader_type': 'FCysfSmokeCS'}),
            (
                'material-pixel',
                {'kind': 'debug_dump', 'source': str(postprocess), 'shader_type': 'FPostProcessMaterialPS'},
            ),
            (
                'material-vertex',
                {'kind': 'debug_dump', 'source': str(postprocess), 'shader_type': 'FPostProcessMaterialVS'},
            ),
            (
                'material-permutation2',
                {
                    'kind': 'debug_dump',
                    'source': str(postprocess),
                    'shader_type': 'FPostProcessMaterialPS',
                    'permutation': 2,
                },
            ),
            (
                'mesh-pixel',
                {
                    'kind': 'debug_dump',
                    'source': str(surface),
                    'shader_type': 'TBasePassPSFNoLightMapPolicy',
                    'vertex_factory': 'FLocalVertexFactory',
                },
            ),
            (
                'mesh-vertex',
                {
                    'kind': 'debug_dump',
                    'source': str(surface),
                    'shader_type': 'TBasePassVSFNoLightMapPolicy',
                    'vertex_factory': 'FLocalVertexFactory',
                },
            ),
            (
                'skin-vertex',
                {
                    'kind': 'debug_dump',
                    'source': str(postprocess),
                    'shader_type': 'TBasePassVSFNoLightMapPolicy',
                    'vertex_factory': 'TGPUSkinVertexFactoryDefault',
                },
            ),
        ]
        results = []
        for name, selection in cases:
            folder = destination / name
            invoke('unreal_capture', {**native, **selection, 'destination': str(folder / 'capture')})
            original = invoke(
                'unreal_import', {'capture': str(folder / 'capture'), 'destination': str(folder / 'working')}
            )
            experiment = original['experiment']
            context = invoke('unreal_prepare', {'experiment': experiment})
            code = context['prompt']['source']
            good = invoke(
                'unreal_propose',
                {'experiment': experiment, 'code': code + '\n// controlled equivalent candidate\n', **native},
            )
            assert good['report']['variants'][-1]['status'] == 'compiled'
            assert not good['report']['variants'][-1]['result']['compilation']['outputs_validated']
            bad = invoke(
                'unreal_propose',
                {
                    'experiment': experiment,
                    'parent': good['variant'],
                    'code': code + '\nCYSF_INTENTIONAL_INVALID_SYNTAX\n',
                    **native,
                },
            )
            assert bad['report']['variants'][-1]['status'] == 'rejected_compile'
            invoke('unreal_export', {'experiment': experiment, 'destination': str(folder / 'export')})
            report = unreal.report(folder / 'export/experiment')
            assert [v['status'] for v in report['variants']] == ['compiled', 'compiled', 'rejected_compile']
            if name == 'global':
                staged = invoke(
                    'unreal_stage',
                    {
                        'experiment': experiment,
                        'variant': good['variant'],
                        'destination': str(folder / 'override-preview'),
                    },
                )
                assert not staged['cook_enabled']
            results.append(
                {
                    'id': name,
                    'selection': report['capture']['selection'],
                    'report': name + '/export/report.json',
                    'sha256': digest(folder / 'export/report.json'),
                    'statuses': [v['status'] for v in report['variants']],
                }
            )
            print(name, report['capture']['selection']['family'], 'compiled; syntax error rejected', flush=True)
    write_json(
        destination / 'qualification.json',
        {
            'version': '0.9.0',
            'engine': str(engine),
            'host': str(host),
            'cases': results,
            'plugin_sha256': digest(host.parent / 'Binaries/Win64/UnrealEditor-CyShaderForge.dll'),
            'scope': 'Compilation and binding ABI only for candidates; GPU baseline demonstrations are qualified separately',
            'gain_claim': None,
        },
    )


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--engine', type=Path, required=True)
    p.add_argument('--host', type=Path, required=True)
    p.add_argument('--surface', type=Path, required=True)
    p.add_argument('--postprocess', type=Path, required=True)
    p.add_argument('--destination', type=Path, required=True)
    a = p.parse_args()
    qualify(*(getattr(a, k).resolve() for k in ('engine', 'host', 'surface', 'postprocess', 'destination')))
