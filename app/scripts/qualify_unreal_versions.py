"""Native loader/compiler compatibility and pre-deserialization build identity guard."""

import argparse
import json
from pathlib import Path
import shutil
import time
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--versions', nargs='+', default=['5.5', '5.6', '5.7', '5.8'])
    parser.add_argument('--engines-directory', type=Path, default=Path('C:/UnrealEngine'))
    args = parser.parse_args()
    dest = args.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    for version in args.versions:
        directory = dest / version
        host = ROOT / (
            'integrations/unreal/Host/ShaderForgeHost.uproject'
            if version == '5.5'
            else f'data/unreal019-hosts/UE_{version}/ShaderForgeHost.uproject'
        )
        with create_runtime(directory / 'runtime', memory_dir=directory / 'memory') as rt:
            actor = rt.authenticate(rt.create_client('Unreal native version qualification')['token'])
            session = rt.create_session(actor, temporary=False)['sessionId']

            def call(op, p, failure=False):
                job = rt.submit(actor, session, op, p)
                while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                    time.sleep(0.1)
                    job = rt.get_job(actor, job['jobId'])
                if failure:
                    if job['state'] != 'Failed':
                        raise ValueError('Foreign native build identity was not rejected')
                    return job
                if job['state'] != 'Completed':
                    raise RuntimeError(str(job.get('error')))
                return job['outputs']

            native = {
                'engine_root': str(args.engines_directory / f'UE_{version}'),
                'host_project': str(host),
                'worker_timeout': 240,
            }
            catalog = call('unreal_capture', {**native, 'kind': 'catalog', 'destination': str(directory / 'catalog')})
            captured = call(
                'unreal_capture',
                {
                    **native,
                    'kind': 'global',
                    'shader_type': 'FCysfSmokeCS',
                    'permutation': 0,
                    'destination': str(directory / 'capture'),
                },
            )
            context = captured['metadata']['compiler_context']
            assert len(context['rendercore_sha256']) == 64 and len(context['engine_build_sha256']) == 64
            exp = call(
                'unreal_import', {'capture': captured['directory'], 'destination': str(directory / 'experiment')}
            )['experiment']
            code = call('unreal_prepare', {'experiment': exp})['prompt']['source']
            result = call(
                'unreal_propose',
                {**native, 'experiment': exp, 'code': code + '\n// unified native version qualification\n'},
            )
            node = next(v for v in result['report']['variants'] if v['id'] == result['variant'])
            assert node['status'] == 'compiled'
            bad = directory / 'foreign-capture'
            shutil.copytree(directory / 'capture', bad)
            manifest = json.loads((bad / 'capture.json').read_text(encoding='utf-8-sig'))
            manifest['compiler_context']['rendercore_sha256'] = '0' * 64
            write_json(bad / 'capture.json', manifest)
            foreign = call(
                'unreal_import', {'capture': str(bad), 'destination': str(directory / 'foreign-experiment')}
            )['experiment']
            rejected = call(
                'unreal_propose',
                {**native, 'experiment': foreign, 'code': code + '\n// invalid build identity control\n'},
                failure=True,
            )
            assert 'RenderCore binary differs' in rejected['error']['message']
            write_json(directory / 'foreign-build-error.json', rejected['error'])
            write_json(
                directory / 'qualification.json',
                {
                    'engine_version': catalog['metadata']['engine_version'],
                    'shader_types': len(catalog['metadata']['shader_types']),
                    'captured_and_compiled': True,
                    'foreign_build_rejected_before_deserialization': True,
                    'compiler_context': context,
                    'gpu_replay': False,
                    'cook_tested': False,
                    'gain_claim': None,
                },
            )
            print('PASS native loader/compiler/build guard', version, flush=True)


if __name__ == '__main__':
    main()
