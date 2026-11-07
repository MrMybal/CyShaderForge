"""Qualify an observed Slate UI pixel/vertex job in a private project; no performance claim."""

import argparse
import json
from pathlib import Path
import re
import time
from cyshaderforge import unreal, unreal_scene
from cyshaderforge.project import write_json, digest
from cyshaderforge.tool import create_runtime


def controls(code, stage='pixel'):
    if stage == 'vertex':
        pattern = r'(\bVOut\.Position\s*=\s*mul\(\s*WorldPosition\s*,\s*SlateView[_.]ViewProjection\s*\)\s*;)'
        if len(re.findall(pattern, code)) != 1:
            raise ValueError('Expected one observed Slate Main vertex-position anchor')
        changes = {
            'correct': '[branch] if (InPosition.x < 0.0f) VOut.Position.x += 0.25f * VOut.Position.w;',
            'probe': 'VOut.Position.x += 0.25f * VOut.Position.w;',
            'incorrect': 'VOut.Position.y += 0.5f * VOut.Position.w;',
        }
        return {role: re.sub(pattern, lambda m: m[0] + '\n' + change, code) for role, change in changes.items()}
    if stage != 'pixel':
        raise ValueError('Choose a pixel or vertex UI qualification')
    pattern = r'(\bOutColor\.rgb\s*=\s*GammaCorrect\(\s*OutColor\.rgb\s*\)\s*;)'
    if len(re.findall(pattern, code)) != 1:
        raise ValueError('Expected one observed Slate Main gamma-output anchor')
    # The correct control differs outside this SImage's nonnegative viewport only.
    # It qualifies the declared cases, and is deliberately not an optimization.
    changes = {
        'correct': '[branch] if (VIn.Position.x < 0.0f) OutColor.rgb += float3(0.25f,0,0);',
        'probe': 'OutColor.rgb += float3(0.25f,0,0);',
        'incorrect': 'OutColor.rgb *= 0.5f;',
    }
    return {role: re.sub(pattern, lambda m: m[0] + '\n' + change, code) for role, change in changes.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--engine', required=True)
    parser.add_argument('--host-project', required=True)
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--worker-timeout', type=int, default=600)
    parser.add_argument('--stage', choices=['pixel', 'vertex'], default='pixel')
    parser.add_argument(
        '--prepare-only',
        action='store_true',
        help='Compile all controls and persist a pending suite; run/resume it later',
    )
    parser.add_argument(
        '--resume', action='store_true', help='Resume an existing compiled qualification after a failed/interrupted run'
    )
    args = parser.parse_args()
    scene = args.scene.resolve()
    value = unreal_scene.load(scene)
    if value.get('rendering', {}).get('capture_source') != 'ui_material':
        raise ValueError('Expected a captured UI material scene')
    if any('time_seconds' not in case for case in value['cases']):
        raise ValueError('Qualification requires an explicit game time in every UI case')
    destination = args.destination.resolve()
    if not args.resume:
        destination.mkdir(parents=True, exist_ok=False)
    native = {
        'engine_root': str(Path(args.engine).resolve()),
        'host_project': str(Path(args.host_project).resolve()),
        'worker_timeout': args.worker_timeout,
    }
    hardware = {'backend': args.backend, 'adapter': args.adapter}
    with create_runtime(destination / 'runtime', memory_dir=destination / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Unreal UI qualification')['token'])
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

        if args.resume:
            saved = json.loads((destination / 'compiled.json').read_text())
            experiment = saved['experiment']
            variants = saved['variants']
            if saved.get('stage', 'pixel') != args.stage:
                raise ValueError('Resume shader stage differs from the compiled controls')
        else:
            captured = call(
                'unreal_capture',
                {
                    **native,
                    **hardware,
                    'kind': 'debug_dump',
                    'source': str(scene.parent / 'material-capture.json'),
                    'shader_type': 'TSlateMaterialShaderPSDefault'
                    if args.stage == 'pixel'
                    else 'TSlateMaterialShaderVSfalse',
                    'stage': args.stage,
                    'permutation': 0,
                    'destination': str(destination / 'capture'),
                },
            )
            experiment = call(
                'unreal_import', {'capture': captured['directory'], 'destination': str(destination / 'experiment')}
            )['experiment']
            prepared = call('unreal_prepare', {'experiment': experiment, 'scene': str(scene)})
            variants = {}
            for role, code in controls(prepared['prompt']['source'], args.stage).items():
                variants[role] = call(
                    'unreal_propose',
                    {
                        **native,
                        'experiment': experiment,
                        'code': code,
                        'changes': 'Controlled UI '
                        + args.stage
                        + ' '
                        + role
                        + ' qualification; no optimization or gain claim',
                    },
                    'compile-' + role,
                )['variant']
        report = unreal.report(experiment)
        nodes = {n['id']: n for n in report['variants']}
        baseline = nodes[report['baseline']]['result']['compilation']
        if report['capture']['selection']['stage'] != args.stage:
            raise ValueError('Compiled control stage differs from the requested qualification')
        expected_backend = 'vulkan' if 'VULKAN' in report['capture']['selection']['shader_format'] else 'd3d12'
        if args.backend != expected_backend:
            raise ValueError('Requested backend differs from the compiled UI shader format')
        for role, vid in variants.items():
            node = nodes[vid]
            if node['status'] != 'compiled' or node['result']['compilation']['bindings'] != baseline['bindings']:
                raise ValueError('UI control did not preserve its compiled binding ABI: ' + role)
            if node['result']['compilation']['output_hash'] == baseline['output_hash']:
                raise ValueError('Expected distinct control code: ' + role)
        write_json(
            destination / 'compiled.json',
            {'experiment': experiment, 'variants': variants, 'stage': args.stage, 'backend': args.backend},
        )
        items = [
            {
                'id': role,
                'experiment': experiment,
                'variant': variants[role],
                'probe_variant': variants['probe'],
                'scene': str(scene),
            }
            for role in ('correct', 'incorrect')
        ]
        suite_root = destination / 'suite'
        if not suite_root.exists():
            call('unreal_scene_suite_create', {'items': items, **hardware, 'destination': str(suite_root)})
        from cyshaderforge.unreal_scene_suite import inspect

        retained = inspect(suite_root)
        if retained['plan']['backend'] != args.backend or retained['plan']['adapter'] != args.adapter:
            raise ValueError('Resume GPU selection differs from the retained suite')
        if any(
            row['scene_sha256'] != digest(scene)
            or row['variant'] != variants[row['id']]
            or row['probe_variant'] != variants['probe']
            for row in retained['plan']['items']
        ):
            raise ValueError('Resume scene or variant selection differs from the retained suite')
        if args.prepare_only:
            print(
                'Prepared '
                + args.stage
                + ' controls; saved suite state '
                + json.dumps(retained['counts'])
                + '. No GPU trial started. Resume with --resume or use the suite operations.',
                flush=True,
            )
            return
        if args.resume and (destination / 'export').exists() and (destination / 'qualification.json').exists():
            complete = inspect(destination / 'export')
            if not complete['finished'] or complete['counts'] != {'passed': 1, 'rejected_outputs': 1}:
                raise ValueError('Previously exported qualification is incomplete')
            if complete['plan'] != retained['plan']:
                raise ValueError('Previously exported qualification has a different plan')
            print('Already qualified: verified completed export; no GPU trial repeated.', flush=True)
            return
        if retained['suite']['items'][0]['state'] != 'passed':
            first = call(
                'unreal_scene_suite_run',
                {'suite': str(suite_root), **native, 'max_items': 1, 'retry_errors': args.resume},
                'run-first',
            )
            if first['counts'] != {'passed': 1, 'pending': 1}:
                raise ValueError('Correct UI control did not pass; inspect the retained readbacks')
        partial = destination / 'partial-export'
        if not partial.exists():
            call('unreal_scene_suite_export', {'suite': str(suite_root), 'destination': str(partial)})
        finished = call(
            'unreal_scene_suite_run', {'suite': str(partial), **native, 'retry_errors': args.resume}, 'run-resumed'
        )
        if finished['counts'] != {'passed': 1, 'rejected_outputs': 1}:
            raise ValueError('Incorrect UI control was not rejected')
        call(
            'unreal_scene_suite_export',
            {'suite': str(destination / 'partial-export'), 'destination': str(destination / 'export')},
        )
        dataset = call('memory_export', {'destination': str(destination / 'dataset')})
        unreal_scene.load(scene)
        if not inspect(destination / 'export')['finished']:
            raise ValueError('Exported UI suite did not independently reopen')
        checked = inspect(destination / 'export')
        references = {}
        repeat_checks = []
        for row, item in zip(checked['plan']['items'], checked['suite']['items']):
            data = unreal.report(destination / 'export' / row['experiment'])
            node = next(n for n in data['variants'] if n['id'] == row['variant'])
            record = next(
                r for r in node['result']['host_validations'] if r['id'] == item['attempts'][-1]['validation_id']
            )
            for case in value['cases']:
                output = next(
                    r for r in record['receipt']['outputs'] if r['id'] == case['id'] and r['phase'] == 'baseline'
                )
                pixels = unreal_scene._pixels(Path(record['directory']), output, case)
                if case['id'] in references:
                    difference = unreal_scene.difference(references[case['id']], pixels, value['comparison'])
                    if difference['failed_channels']:
                        raise ValueError('Reference changed between independent UI workers: ' + case['id'])
                    repeat_checks.append({'id': case['id'], **difference})
                else:
                    references[case['id']] = pixels
        write_json(
            destination / 'qualification.json',
            {
                'schemaVersion': 1,
                'kind': 'ui_material_' + args.stage,
                'cases': len(value['cases']),
                'counts': finished['counts'],
                'configurations': finished['configurations'],
                'new_worker_trials': 2,
                'readbacks': 10 * len(value['cases']),
                'partial_export_resume': True,
                'cross_worker_references': repeat_checks,
                'memory_labels': dataset['manifest']['outcomes'],
                'benchmarked': False,
                'gain_claim': None,
                'cook_enabled': False,
            },
        )
        print('PASS: real UI material, correct control and wrong-output rejection', flush=True)


if __name__ == '__main__':
    main()
