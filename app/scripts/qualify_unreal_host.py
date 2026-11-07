"""Real host correctness cycle; deliberately contains no performance benchmark."""

import argparse
from pathlib import Path
import time
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge import unreal


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--engine', default='C:/UnrealEngine/UE_5.5')
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--worker-timeout', type=int, default=300)
    parser.add_argument('--feature-level', choices=['sm5', 'sm6'], default='sm6')
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Use a new qualification directory')
    dest.mkdir(parents=True)
    native = {
        'engine_root': args.engine,
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': args.worker_timeout,
    }
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Host correctness qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(operation, p):
            print(operation, flush=True)
            job = runtime.submit(actor, session, operation, p)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = runtime.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                write_json(dest / (operation + '-error.json'), job.get('error'))
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        capture = call(
            'unreal_capture',
            {
                'kind': 'global',
                'shader_type': 'FCysfSmokeCS',
                'permutation': 0,
                'destination': str(dest / 'capture'),
                'backend': args.backend,
                'adapter': args.adapter,
                'feature_level': args.feature_level,
                **native,
            },
        )
        imported = call('unreal_import', {'capture': capture['directory'], 'destination': str(dest / 'experiment')})
        root = imported['experiment']
        prepared = call('unreal_prepare', {'experiment': root})
        code = prepared['prompt']['source']
        good = call(
            'unreal_propose',
            {
                'experiment': root,
                'code': code + '\n// Controlled equivalent candidate\n',
                'changes': 'Append a comment only',
                **native,
            },
        )
        good_check = call(
            'unreal_validate',
            {
                'experiment': root,
                'variant': good['variant'],
                'backend': args.backend,
                'adapter': args.adapter,
                **native,
            },
        )
        assert good_check['passed']
        assert code.count('17u') == 1
        wrong = call(
            'unreal_propose',
            {
                'experiment': root,
                'code': code.replace('17u', '19u'),
                'changes': 'Deliberately change output values',
                **native,
            },
        )
        wrong_check = call(
            'unreal_validate',
            {
                'experiment': root,
                'variant': wrong['variant'],
                'backend': args.backend,
                'adapter': args.adapter,
                **native,
            },
        )
        assert not wrong_check['passed']
        exported = call('unreal_export', {'experiment': root, 'destination': str(dest / 'export')})
        call('memory_export', {'destination': str(dest / 'dataset')})
        write_json(
            dest / 'qualification.json',
            {
                'schemaVersion': 1,
                'backend': args.backend,
                'feature_level': args.feature_level,
                'adapter_requested': args.adapter,
                'good_variant': good['variant'],
                'wrong_variant': wrong['variant'],
                'good_passed': True,
                'wrong_rejected': True,
                'cases_per_validation': len(good_check['validation']['receipt']['cases']),
                'hardware': good_check['validation']['receipt']['hardware'],
                'export': exported,
                'scope': 'Controlled host correctness only; no performance measurement',
            },
        )
        assert unreal.report(dest / 'export/experiment')['gain_claim'] is None
    print('Host qualification complete', flush=True)


if __name__ == '__main__':
    main()
