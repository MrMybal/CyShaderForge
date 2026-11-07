"""Real Material/Mesh Material native cook job, renderer validation and durable recook."""

import argparse
import json
from pathlib import Path
import re
import time
from cyshaderforge.project import write_json
from cyshaderforge.tool import create_runtime


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--engine', required=True)
    p.add_argument('--host-project', required=True)
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--adapter', type=int, default=0)
    a = p.parse_args()
    dest = a.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    native = {'engine_root': a.engine, 'host_project': a.host_project, 'worker_timeout': 1800}
    hardware = {'backend': 'd3d12', 'adapter': a.adapter}
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as rt:
        actor = rt.authenticate(rt.create_client('Material cook qualification')['token'])
        session = rt.create_session(actor, temporary=False)['sessionId']

        def call(op, params):
            print(op, flush=True)
            job = rt.submit(actor, session, op, params)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = rt.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                write_json(dest / (op + '-error.json'), job)
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        scene = call(
            'unreal_scene_fixture', {**native, **hardware, 'kind': 'surface', 'destination': str(dest / 'scene')}
        )
        cooked = call(
            'unreal_cook',
            {
                **native,
                'maps': ['/Game/CysfScene/Scene'],
                'capture_filter': 'M_Surface',
                'destination': str(dest / 'reference-cook'),
            },
        )
        rows = [
            r
            for r in cooked['metadata']['captures']
            if r['selection']['shader_type'] == 'TBasePassPSFNoLightMapPolicy'
            and r['selection'].get('vertex_factory') == 'FLocalVertexFactory'
            and r['selection'].get('permutation_id') == 0
            and not r['selection'].get('shader_pipeline')
        ]
        if len(rows) != 1:
            raise ValueError(f'Expected one exact BasePass mesh pixel cook job, got {len(rows)}')
        captured = rows[0]
        exp = call(
            'unreal_import',
            {'capture': str(dest / 'reference-cook' / captured['directory']), 'destination': str(dest / 'experiment')},
        )['experiment']
        code = call('unreal_prepare', {'experiment': exp, 'scene': scene['scene']})['prompt']['source']
        changed, count = re.subn(r'(PixelMaterialInputs.EmissiveColor\s*=\s*)([^;]+);', r'\1(\2)+float3(4,0,0);', code)
        if count != 1:
            raise ValueError('Controlled Material emissive anchor changed')
        good = call(
            'unreal_propose',
            {**native, 'experiment': exp, 'code': code + '\n// Material exact cook-job equivalence control\n'},
        )['variant']
        probe = call(
            'unreal_propose',
            {**native, 'experiment': exp, 'code': changed, 'changes': 'Deliberately visible material coverage probe'},
        )['variant']
        bad = call('unreal_propose', {**native, 'experiment': exp, 'code': changed + '\n// wrong candidate\n'})[
            'variant'
        ]
        common = {**native, **hardware, 'experiment': exp, 'scene': scene['scene'], 'probe_variant': probe}
        valid = call('unreal_scene_validate', {**common, 'variant': good})
        if not valid['passed']:
            raise ValueError('Exact Material cook artifact did not pass renderer validation')
        rejected = call('unreal_scene_validate', {**common, 'variant': bad})
        if rejected['passed'] or rejected['validation']['state'] != 'rejected_outputs':
            raise ValueError('Wrong Material candidate was not rejected by scene images')
        staged = call(
            'unreal_stage',
            {
                'experiment': exp,
                'variant': good,
                'validation_id': valid['validation']['id'],
                'destination': str(dest / 'override-package'),
            },
        )
        installed = call('unreal_override_install', {**native, 'package': staged['directory']})
        write_json(dest / 'installation.json', installed)
        recook = call(
            'unreal_cook',
            {
                **native,
                'maps': ['/Game/CysfScene/Scene'],
                'required_contexts': [captured['context_id']],
                'destination': str(dest / 'candidate-cook'),
            },
        )
        if not recook['metadata']['required_contexts_exercised']:
            raise ValueError('Cook did not exercise the validated exact Material override')
        call('unreal_export', {'experiment': exp, 'destination': str(dest / 'export')})
        call('unreal_scene_export', {'scene': scene['scene'], 'destination': str(dest / 'scene-export')})
        call('memory_export', {'destination': str(dest / 'dataset')})
        write_json(
            dest / 'qualification.json',
            {
                'engine_version': cooked['metadata']['engine_version'],
                'selection': captured['selection'],
                'context_id': captured['context_id'],
                'correct_scene_validated': True,
                'wrong_rejected': True,
                'cases': len(valid['validation']['assessment']['cases']),
                'override_applied_during_cook': True,
                'transaction': installed['transaction'],
                'benchmarked': False,
                'gain_claim': None,
                'scope': 'Exact standard unlit Mesh Material/BasePass pixel job in declared renderer views and a real audited cook; packaged scene behavior remains separate',
            },
        )
        print('PASS exact Material cook -> renderer -> durable recook', flush=True)


if __name__ == '__main__':
    main()
