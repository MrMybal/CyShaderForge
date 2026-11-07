"""Real source-engine cook -> GPU oracle -> durable override -> audited recook.

Requires an already built private source engine, host, and enabled Runtime Harness.
This script makes no timing/gain claim. Package and execute the recooked game separately.
"""

import argparse
import json
from pathlib import Path
import re
import time
from cyshaderforge.project import write_json
from cyshaderforge.tool import create_runtime


def shared_variant(source):
    signature = source.index('void MainCS(')
    opening = source.index('{', signature)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    attribute = source.rfind('[numthreads', 0, signature)
    if attribute < 0 or 'ThreadId' not in source[signature:opening]:
        raise ValueError('Controlled Runtime Probe signature changed')
    body = '''{
    CysfShared[ThreadId.x % 64u] = (ThreadId.x * 17u) ^ 0x5a5au;
    GroupMemoryBarrierWithGroupSync();
    if (ThreadId.x < Count) Output[ThreadId.x] = CysfShared[ThreadId.x % 64u];
}'''
    return source[:attribute] + 'groupshared uint CysfShared[64];\n' + source[attribute:opening] + body + source[end:]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--engine', required=True)
    p.add_argument('--host-project', required=True)
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--map', default='/Game/CysfScene/Scene')
    p.add_argument('--adapter', type=int, default=0)
    p.add_argument('--worker-timeout', type=int, default=1800)
    p.add_argument('--resume', action='store_true')
    a = p.parse_args()
    dest = a.destination.resolve()
    dest.mkdir(parents=True, exist_ok=a.resume)
    native = {'engine_root': a.engine, 'host_project': a.host_project, 'worker_timeout': a.worker_timeout}
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as rt:
        actor = rt.authenticate(rt.create_client('Cook roundtrip qualification')['token'])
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

        first = (
            {'metadata': json.loads((dest / 'reference-cook/cook.json').read_text())}
            if a.resume
            else call(
                'unreal_cook',
                {
                    **native,
                    'maps': [a.map],
                    'capture_filter': 'FCysfRuntimeProbeCS',
                    'destination': str(dest / 'reference-cook'),
                },
            )
        )
        rows = [
            r
            for r in first['metadata']['captures']
            if r['selection']['shader_type'] == 'FCysfRuntimeProbeCS' and r['selection']['shader_format'] == 'PCD3D_SM6'
        ]
        if len(rows) != 1:
            raise ValueError(f'Expected one actual runtime compute cook job, found {len(rows)}')
        captured = rows[0]
        exp = (
            str(dest / 'experiment')
            if a.resume
            else call(
                'unreal_import',
                {
                    'capture': str(dest / 'reference-cook' / captured['directory']),
                    'destination': str(dest / 'experiment'),
                },
            )['experiment']
        )
        code = call('unreal_prepare', {'experiment': exp})['prompt']['source']
        if a.resume:
            from cyshaderforge.history import History
            from cyshaderforge import unreal

            report = unreal.report(exp)
            with History(Path(exp), writable=False) as history:
                good = next(
                    v['id']
                    for v in report['variants']
                    if 'groupshared uint CysfShared[64]' in (history.source_dir(v['id']) / 'source.hlsl').read_text()
                )
                wrong = next(
                    v['id']
                    for v in report['variants']
                    if '0x5a5b' in (history.source_dir(v['id']) / 'source.hlsl').read_text().lower()
                )
        else:
            proposed = call(
                'unreal_propose',
                {
                    **native,
                    'experiment': exp,
                    'code': shared_variant(code),
                    'changes': 'Controlled shared-memory variant; correctness only, no gain claim',
                },
            )
            good = proposed['variant']
            report = proposed['report']
        original = next(v for v in report['variants'] if v['id'] == report['baseline'])
        candidate = next(v for v in report['variants'] if v['id'] == good)
        if original['result']['compilation']['output_hash'] == candidate['result']['compilation']['output_hash']:
            raise ValueError(
                'Controlled candidate is binary-identical; choose a transformation producing distinct executable code'
            )
        wrong_code, count = re.subn('0x5a5a', '0x5a5b', code, flags=re.IGNORECASE)
        if count != 1:
            raise ValueError('Controlled wrong-output anchor changed')
        if not a.resume:
            wrong = call('unreal_propose', {**native, 'experiment': exp, 'code': wrong_code})['variant']
        valid = call(
            'unreal_validate', {**native, 'experiment': exp, 'variant': good, 'backend': 'd3d12', 'adapter': a.adapter}
        )
        if not valid['passed']:
            raise ValueError('Controlled correct candidate failed its independent GPU oracle')
        rejected = call(
            'unreal_validate', {**native, 'experiment': exp, 'variant': wrong, 'backend': 'd3d12', 'adapter': a.adapter}
        )
        if rejected['passed']:
            raise ValueError('Deliberately incorrect candidate was not rejected')
        package = call(
            'unreal_stage',
            {
                'experiment': exp,
                'variant': good,
                'destination': str(dest / 'override-package'),
                'validation_id': valid['validation']['id'],
            },
        )
        installed = call('unreal_override_install', {**native, 'package': package['directory']})
        write_json(dest / 'installation.json', installed)
        recook = call(
            'unreal_cook',
            {
                **native,
                'maps': [a.map],
                'required_contexts': [captured['context_id']],
                'destination': str(dest / 'candidate-cook'),
            },
        )
        if not recook['metadata']['required_contexts_exercised']:
            raise ValueError('Cook succeeded but did not exercise the selected exact job override')
        output = call('unreal_export', {'experiment': exp, 'destination': str(dest / 'export')})
        call('memory_export', {'destination': str(dest / 'dataset')})
        report = valid['report']
        node = next(v for v in report['variants'] if v['id'] == good)
        write_json(
            dest / 'qualification.json',
            {
                'engine_version': first['metadata']['engine_version'],
                'context_id': captured['context_id'],
                'good': good,
                'wrong': wrong,
                'correct_validated': True,
                'wrong_rejected': True,
                'override_applied_during_cook': True,
                'output_hash': node['result']['compilation']['output_hash'],
                'transaction': installed['transaction'],
                'experiment_export': output['directory'],
                'game_runtime_verified': False,
                'gain_claim': None,
                'benchmarked': False,
            },
        )
        print('PASS native exact-job cook override; runtime packaging remains a separate check', flush=True)


if __name__ == '__main__':
    main()
