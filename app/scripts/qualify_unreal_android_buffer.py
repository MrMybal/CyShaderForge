"""Compile and qualify the fixed Unreal buffer ABI; these controls do not claim gains."""

import argparse
import json
from pathlib import Path
import time
from cyshaderforge import unreal
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge.unreal_compute_plan import load
from cyshaderforge.unreal_jobs import inventory


def controls(source):
    marker = '[numthreads(64,1,1)]'
    expression = '(Input[ThreadId.x] * Multiplier + Addend) ^ XorMask;'
    if source.count(marker) != 1 or source.count(expression) != 1 or source.count('\n}') != 1:
        raise ValueError('Controlled buffer shader anchors changed')
    correct = (
        source[: source.index(marker)]
        + '''groupshared uint Shared[64];
[numthreads(64,1,1)]
void MainCS(uint3 ThreadId : SV_DispatchThreadID, uint3 GroupThreadId : SV_GroupThreadID)
{
    uint Slot = (GroupThreadId.x + 1u) & 63u;
    uint Source = (ThreadId.x & ~63u) + Slot;
    Shared[Slot] = Source < Count ? Input[Source] : 0u;
    GroupMemoryBarrierWithGroupSync();
    if (ThreadId.x < Count)
        Output[ThreadId.x] = (Shared[GroupThreadId.x] * Multiplier + Addend) ^ XorMask;
}
'''
    )
    return {
        'correct': correct,
        'incorrect': source.replace('^ XorMask;', '^ XorMask ^ 1u;'),
        'guard': source.replace('\n}', '\n    if (ThreadId.x == 0u) Output[Count] = 0u;\n}'),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', required=True)
    parser.add_argument('--host-project', required=True)
    parser.add_argument('--apk', required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--capture', help='Existing audited Android cook directory; otherwise perform a fresh cook')
    parser.add_argument('--compute-plan', default=str(ROOT / 'examples/unreal/buffer-compute-plan.v1.json'))
    parser.add_argument('--android-device', default='')
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    plan = load(args.compute_plan)
    destination = args.destination.resolve()
    destination.mkdir(parents=True)
    native = {
        'engine_root': str(Path(args.engine).resolve()),
        'host_project': str(Path(args.host_project).resolve()),
        'worker_timeout': 600,
    }
    with create_runtime(destination / 'runtime', memory_dir=destination / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Unreal buffer qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(operation, parameters, label=None):
            print(label or operation, flush=True)
            job = runtime.submit(actor, session, operation, parameters)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = runtime.get_job(actor, job['jobId'])
            write_json(
                destination / ((label or operation) + '.json'),
                job.get('outputs') or {'state': job['state'], 'error': job.get('error')},
            )
            if job['state'] != 'Completed':
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        if args.capture:
            cook = Path(args.capture).resolve()
        else:
            cooked = call(
                'unreal_cook',
                {
                    **native,
                    'maps': ['/Game/CysfScene/Scene'],
                    'target_platform': 'Android_ASTC',
                    'capture_filter': 'FCysfBufferProbeCS',
                    'destination': str(destination / 'cook'),
                    'worker_timeout': 1800,
                },
            )
            cook = Path(cooked['directory'])
        jobs = inventory(cook / 'index.json', shader_type='FCysfBufferProbeCS')['jobs']
        selected = [
            r
            for r in jobs
            if r['selection'].get('shader_type') == 'FCysfBufferProbeCS'
            and r['selection'].get('shader_format') == 'SF_VULKAN_ES31_ANDROID'
        ]
        if len(selected) != 1:
            raise ValueError('Select one audited mobile FCysfBufferProbeCS compiler job')
        experiment = call(
            'unreal_import',
            {'capture': str((cook / selected[0]['file']).parent), 'destination': str(destination / 'experiment')},
        )['experiment']
        source = unreal.prepare(experiment)['prompt']['source']
        variants = {}
        for role, code in controls(source).items():
            result = call(
                'unreal_propose',
                {
                    **native,
                    'experiment': experiment,
                    'code': code,
                    'changes': 'Controlled buffer ' + role + ' qualification; no optimization/gain claim',
                },
                'compile-' + role,
            )
            variants[role] = result['variant']
        report = unreal.report(experiment)
        nodes = {n['id']: n for n in report['variants']}
        original = nodes[report['baseline']]['result']['compilation']
        for role, vid in variants.items():
            node = nodes[vid]
            if node['status'] != 'compiled' or node['result']['compilation']['bindings'] != original['bindings']:
                raise ValueError('Control did not compile with the original ABI: ' + role)
            if node['result']['compilation']['output_hash'] == original['output_hash']:
                raise ValueError('Qualification requires distinct native control code: ' + role)
        rows = [
            {
                'id': role,
                'kind': 'buffer_compute',
                'experiment': experiment,
                'variant': vid,
                'apk': str(Path(args.apk).resolve()),
                'compute_plan': plan,
            }
            for role, vid in variants.items()
        ]
        prepared = call('unreal_android_campaign_create', {'items': rows, 'destination': str(destination / 'campaign')})
        write_json(
            destination / 'compiled.json',
            {'experiment': experiment, 'variants': variants, 'campaign': prepared['directory']},
        )
        call('unreal_android_campaign_preview', {'campaign': prepared['directory']})
        if args.prepare_only:
            print('Prepared. Run/resume the saved campaign through CLI, SDK/MCP or CyUI.', flush=True)
            return
        checked = call(
            'unreal_android_campaign_run',
            {'campaign': prepared['directory'], 'android_device': args.android_device, 'worker_timeout': 180},
        )
        if checked['counts'] != {'passed': 1, 'rejected_outputs': 2}:
            raise ValueError('Unexpected control results; inspect retained campaign attempts')
        call(
            'unreal_android_campaign_export',
            {'campaign': prepared['directory'], 'destination': str(destination / 'export')},
        )
        call('memory_export', {'destination': str(destination / 'dataset')})
        write_json(
            destination / 'qualification.json',
            {
                'counts': checked['counts'],
                'new_device_trials': 9,
                'readbacks': 9 * len(plan['cases']),
                'cases': len(plan['cases']),
                'configurations': checked['configurations'],
                'benchmarked': False,
                'gain_claim': None,
            },
        )
        print('PASS: correct buffer outputs, wrong-output rejection and guard-corruption rejection', flush=True)


if __name__ == '__main__':
    main()
