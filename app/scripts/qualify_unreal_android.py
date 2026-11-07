"""Real Android cook/compile/APK/oracle roundtrip for the controlled Global Shader.

Only the generated private host's RuntimeProbe.usf is changed, with guarded
restoration. Correct and deliberately wrong variants are independently checked
on the selected device; this script makes no performance claim.
"""

import argparse
import difflib
import json
from pathlib import Path
import time
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.tool import create_runtime
from scripts.qualify_unreal_cook import shared_variant


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', required=True)
    parser.add_argument('--host-project', required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--android-device', default='')
    parser.add_argument('--skip-build', action='store_true')
    parser.add_argument('--worker-timeout', type=int, default=1800)
    a = parser.parse_args()
    host = Path(a.host_project).resolve()
    dest = a.destination.resolve()
    preparation = json.loads((host.parent / 'host-preparation.json').read_text(encoding='utf8'))
    if not preparation.get('android') or not preparation.get('harness_enabled'):
        raise ValueError('Use a generated private --android --harness host')
    shader = host.parent / 'Plugins/CyShaderForgeHarness/Shaders/Private/RuntimeProbe.usf'
    template = ROOT / 'integrations/unreal/CyShaderForgeHarness/Shaders/Private/RuntimeProbe.usf'
    if digest(shader) != digest(template):
        raise ValueError('Private controlled shader differs from the checked-in fixture')
    original = shader.read_bytes()
    last = original
    dest.mkdir(parents=True)
    native = dict(engine_root=str(Path(a.engine).resolve()), host_project=str(host), worker_timeout=a.worker_timeout)
    device = dict(android_device=a.android_device, worker_timeout=180)
    try:
        with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as rt:
            actor = rt.authenticate(rt.create_client('Unreal Android roundtrip')['token'])
            session = rt.create_session(actor, temporary=False)['sessionId']

            def call(op, p):
                print(op, flush=True)
                job = rt.submit(actor, session, op, p)
                while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                    time.sleep(0.1)
                    job = rt.get_job(actor, job['jobId'])
                if job['state'] != 'Completed':
                    write_json(dest / (op + '-error.json'), job)
                    raise RuntimeError(str(job.get('error')))
                return job['outputs']

            cook = call(
                'unreal_cook',
                {
                    **native,
                    'maps': ['/Game/CysfScene/Scene'],
                    'target_platform': 'Android_ASTC',
                    'capture_filter': 'FCysfRuntimeProbeCS',
                    'destination': str(dest / 'capture'),
                },
            )
            captures = [
                r
                for r in cook['metadata']['captures']
                if r['selection']['shader_type'] == 'FCysfRuntimeProbeCS'
                and r['selection']['shader_format'] == 'SF_VULKAN_ES31_ANDROID'
            ]
            if len(captures) != 1:
                raise ValueError('Expected one controlled mobile Global Shader cook job')
            experiment = call(
                'unreal_import',
                {'capture': str(dest / 'capture' / captures[0]['directory']), 'destination': str(dest / 'experiment')},
            )['experiment']
            code = call('unreal_prepare', {'experiment': experiment})['prompt']['source']
            correct = call(
                'unreal_propose',
                {
                    **native,
                    'experiment': experiment,
                    'code': shared_variant(code),
                    'changes': 'Controlled shared-memory mobile variant; no gain claim',
                },
            )
            wrong = call(
                'unreal_propose',
                {
                    **native,
                    'experiment': experiment,
                    'code': code.replace('0x5a5a', '0x5a5b'),
                    'changes': 'Deliberate wrong-output qualification control',
                },
            )

            def package(name):
                return call(
                    'unreal_android_package',
                    {
                        **native,
                        'maps': ['/Game/CysfScene/Scene'],
                        'skip_build': a.skip_build,
                        'destination': str(dest / name),
                    },
                )['metadata']['apk']

            baseline_apk = package('original-apk')
            patchdir = dest / 'patches'
            patchdir.mkdir()
            results = {}
            for name, source, variant in [
                ('correct', shared_variant(original.decode('utf-8-sig')), correct['variant']),
                ('incorrect', original.decode('utf-8-sig').replace('0x5a5a', '0x5a5b'), wrong['variant']),
            ]:
                if shader.read_bytes() != last:
                    raise ValueError('Private shader was edited concurrently; it will not be overwritten')
                last = source.encode('utf8')
                shader.write_bytes(last)
                (patchdir / (name + '.diff')).write_text(
                    ''.join(
                        difflib.unified_diff(
                            original.decode('utf-8-sig').splitlines(True),
                            source.splitlines(True),
                            fromfile='RuntimeProbe.usf',
                            tofile='RuntimeProbe.usf',
                        )
                    ),
                    encoding='utf8',
                )
                apk = package(name + '-apk')
                results[name] = call(
                    'unreal_android_validate',
                    {
                        **device,
                        'experiment': experiment,
                        'variant': variant,
                        'baseline_apk': baseline_apk,
                        'candidate_apk': apk,
                    },
                )
                if results[name]['passed'] != (name == 'correct'):
                    raise ValueError('Unexpected Android correctness verdict for ' + name)
            exported = call('unreal_export', {'experiment': experiment, 'destination': str(dest / 'export')})
            write_json(
                dest / 'qualification.json',
                {
                    'schemaVersion': 1,
                    'context_id': captures[0]['context_id'],
                    'correct_validated': True,
                    'incorrect_rejected': True,
                    'experiment_export': exported['directory'],
                    'correct_variant': correct['variant'],
                    'incorrect_variant': wrong['variant'],
                    'benchmarked': False,
                    'gain_claim': None,
                    'scope': 'Exact compiled controlled Android Global Shader hashes in normal cooked APKs; no arbitrary Material contribution or whole-game gain',
                },
            )
            print('PASS: original, correct and deliberately incorrect cooked Android variants', flush=True)
    finally:
        if shader.read_bytes() == last:
            shader.write_bytes(original)
        else:
            raise RuntimeError(
                'Concurrent private shader edit retained; restore the original fixture manually from the checked-in source'
            )


if __name__ == '__main__':
    main()
