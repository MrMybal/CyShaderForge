"""Real Unreal renderer qualification. Correctness and reachability, never a gain claim."""

import argparse
import json
from pathlib import Path
import re
import time
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge import unreal


def probe_source(code, kind):
    if kind in ('lit_pixel', 'post_process'):
        kind = 'mesh_pixel'
    patterns = {
        'mesh_pixel': (r'(PixelMaterialInputs.EmissiveColor\s*=\s*)([^;]+);', r'\1(\2) + float3(4,0,0);'),
        'mesh_vertex': (
            r'(Output.Position\s*=\s*MakePrecise\(\s*ClipSpacePosition\s*\)\s*;)',
            r'\1 Output.Position.x += 0.25f * Output.Position.w;',
        ),
        'global_pixel': (r'(OutColor\s*=\s*float4\(SceneColorValue.rgb,[^;]+;)', r'\1 OutColor.rgb += float3(4,0,0);'),
        'global_vertex': (
            r'(DrawRectangle\(\s*float4\(\s*InPosition,\s*0,\s*1\s*\),\s*InUV,\s*Output.Position,\s*Output.UV\);)',
            r'\1 Output.Position.x += 0.25f * Output.Position.w;',
        ),
    }
    changed, count = re.subn(*patterns[kind], code)
    if count != 1:
        raise ValueError(f'Qualification probe requires exactly one {kind} anchor, found {count}')
    return changed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--scene', type=Path, required=True)
    parser.add_argument(
        '--kind',
        choices=['mesh_pixel', 'mesh_vertex', 'global_pixel', 'global_vertex', 'lit_pixel', 'post_process'],
        required=True,
    )
    parser.add_argument('--engine', default='C:/UnrealEngine/UE_5.5')
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    parser.add_argument('--host-project', default=str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'))
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--worker-timeout', type=int, default=180)
    args = parser.parse_args()
    dest = args.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    scene = args.scene.resolve()
    native = {'engine_root': args.engine, 'host_project': args.host_project, 'worker_timeout': args.worker_timeout}
    hardware = {'backend': args.backend, 'adapter': args.adapter}
    types = {
        'mesh_pixel': 'TBasePassPSFNoLightMapPolicy',
        'mesh_vertex': 'TBasePassVSFNoLightMapPolicy',
        'global_pixel': 'FSceneCapturePS',
        'global_vertex': 'FScreenVS',
        'lit_pixel': 'TBasePassPSFNoLightMapPolicy',
        'post_process': 'FPostProcessMaterialPS',
    }
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Unreal scene qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(op, p):
            print(op, flush=True)
            job = runtime.submit(actor, session, op, p)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = runtime.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                write_json(dest / (op + '-error.json'), job)
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        if args.kind.startswith('mesh') or args.kind in ('lit_pixel', 'post_process'):
            captured = call(
                'unreal_capture',
                {
                    **native,
                    **hardware,
                    'kind': 'debug_dump',
                    'source': str(scene.parent / 'material-capture.json'),
                    'shader_type': types[args.kind],
                    'vertex_factory': '' if args.kind == 'post_process' else 'FLocalVertexFactory',
                    'permutation': 0,
                    'destination': str(dest / 'capture'),
                },
            )
        else:
            captured = call(
                'unreal_capture',
                {
                    **native,
                    **hardware,
                    'kind': 'global',
                    'shader_type': types[args.kind],
                    'permutation': 0,
                    'destination': str(dest / 'capture'),
                },
            )
        exp = call('unreal_import', {'capture': captured['directory'], 'destination': str(dest / 'experiment')})[
            'experiment'
        ]
        prepared = call('unreal_prepare', {'experiment': exp, 'scene': str(scene)})
        code = prepared['prompt']['source']
        wrong = probe_source(code, args.kind)
        good = call(
            'unreal_propose',
            {**native, 'experiment': exp, 'code': code + '\n// equivalent scene qualification control\n'},
        )['variant']
        probe = call(
            'unreal_propose',
            {**native, 'experiment': exp, 'code': wrong, 'changes': 'Deliberately different shader coverage probe'},
        )['variant']
        bad = call(
            'unreal_propose', {**native, 'experiment': exp, 'code': wrong + '\n// deliberately wrong candidate\n'}
        )['variant']
        write_json(dest / 'variants.json', {'experiment': exp, 'good': good, 'probe': probe, 'bad': bad})
        common = {**native, **hardware, 'experiment': exp, 'probe_variant': probe, 'scene': str(scene)}
        valid = call('unreal_scene_validate', {**common, 'variant': good})
        write_json(dest / 'good.json', valid)
        assert valid['passed'], valid['validation']['assessment']
        rejected = call('unreal_scene_validate', {**common, 'variant': bad})
        write_json(dest / 'wrong.json', rejected)
        assert not rejected['passed'] and rejected['validation']['state'] == 'rejected_outputs', rejected['validation'][
            'assessment'
        ]
        if args.kind.startswith('mesh') or args.kind == 'lit_pixel':
            from cyshaderforge.unreal_scene import snapshot

            away_file = snapshot(scene, dest / 'away-scene')
            away = json.loads(away_file.read_text())
            away['cases'] = [{**away['cases'][0], 'id': 'away', 'rotation': [0, 0, 0]}]
            write_json(away_file, away)
            uncovered = call('unreal_scene_validate', {**common, 'scene': str(away_file), 'variant': good})
            assert not uncovered['passed'] and uncovered['validation']['state'] == 'inconclusive', uncovered[
                'validation'
            ]['assessment']
            write_json(dest / 'uncovered.json', uncovered)
        exported = call('unreal_export', {'experiment': exp, 'destination': str(dest / 'export')})
        unreal.report(Path(exported['directory']) / 'experiment')
        dataset = call('memory_export', {'destination': str(dest / 'dataset')})
        write_json(
            dest / 'qualification.json',
            {
                'schemaVersion': 1,
                'kind': args.kind,
                'backend': args.backend,
                'requested_adapter': args.adapter,
                'hardware': valid['validation']['receipt']['hardware'],
                'good_passed': True,
                'wrong_rejected': True,
                'uncovered_inconclusive': args.kind.startswith('mesh') or args.kind == 'lit_pixel',
                'cases': len(valid['validation']['assessment']['cases']),
                'gain_claim': None,
                'benchmarked': False,
                'cook_enabled': False,
                'memory_labels': dataset['manifest']['outcomes'],
            },
        )
        print('PASS', args.kind, args.backend, args.adapter, flush=True)


if __name__ == '__main__':
    main()
