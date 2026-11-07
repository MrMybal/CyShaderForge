"""Real Unreal raster artifact replay; controlled family/stage only, no GPU benchmark."""

import argparse
from pathlib import Path
import re
import time
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument(
        '--kind',
        choices=[
            'vertex',
            'pixel',
            'material',
            'material_parameters',
            'material_texture',
            'material_mips',
            'material_trilinear',
            'material_array',
        ],
        required=True,
    )
    parser.add_argument('--capture', type=Path, help='Reuse a verified existing capture in a new experiment')
    parser.add_argument('--engine', default='C:/UnrealEngine/UE_5.5')
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--worker-timeout', type=int, default=180)
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Choose a new qualification directory')
    dest.mkdir(parents=True)
    native = {
        'engine_root': args.engine,
        'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
        'worker_timeout': args.worker_timeout,
    }
    hardware = {'backend': args.backend, 'adapter': args.adapter}
    shader_type = {
        'vertex': 'FCysfRasterVS',
        'pixel': 'FCysfRasterPS',
        'material': 'FCysfMaterialPreviewPS',
        'material_parameters': 'FCysfMaterialPreviewPS',
        'material_texture': 'FCysfMaterialTexturePS',
        'material_mips': 'FCysfMaterialMipPS',
        'material_trilinear': 'FCysfMaterialTrilinearPS',
        'material_array': 'FCysfMaterialArrayPS',
    }[args.kind]
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Raster correctness qualification')['token'])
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

        if args.capture:
            captured = {'directory': str(args.capture.resolve())}
        elif args.kind in (
            'material',
            'material_parameters',
            'material_texture',
            'material_mips',
            'material_trilinear',
            'material_array',
        ):
            captured = call(
                'unreal_capture',
                {
                    **native,
                    **hardware,
                    'kind': args.kind + '_fixture' if args.kind != 'material' else 'material_fixture',
                    'destination': str(dest / 'material'),
                },
            )
            captured = call(
                'unreal_capture',
                {
                    **native,
                    'kind': 'debug_dump',
                    'source': str(Path(captured['directory']) / 'material-capture.json'),
                    'shader_type': shader_type,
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
                    'shader_type': shader_type,
                    'destination': str(dest / 'capture'),
                },
            )
        imported = call('unreal_import', {'capture': captured['directory'], 'destination': str(dest / 'experiment')})
        experiment = imported['experiment']
        prepared = call('unreal_prepare', {'experiment': experiment})
        code = prepared['prompt']['source']
        good = call(
            'unreal_propose',
            {**native, 'experiment': experiment, 'code': code + '\n// CYSF equivalent raster control\n'},
        )
        good_result = call(
            'unreal_validate', {**native, **hardware, 'experiment': experiment, 'variant': good['variant']}
        )
        assert good_result['passed']
        entry = 'MainVS' if args.kind == 'vertex' else 'MainPS'
        wrong, count = re.subn(r'\b' + entry + r'\s*\(', 'CysfOriginalEntry(', code)
        assert count == 1, count
        wrong += '\n' + (
            'float4 MainPS(float4 P:SV_Position):SV_Target0 {return CysfOriginalEntry(float4(P.xy+float2(1,0),P.zw));}\n'
            if args.kind in ('material_texture', 'material_mips', 'material_trilinear', 'material_array')
            else 'float4 MainPS(float4 P:SV_Position):SV_Target0 {return saturate(CysfOriginalEntry(P));}\n'
            if args.kind == 'material_parameters'
            else 'float4 MainVS(uint V:SV_VertexID):SV_Position {float4 P=CysfOriginalEntry(V); P.xy*=0.5f; return P;}\n'
            if args.kind == 'vertex'
            else 'float4 MainPS(float4 P:SV_Position):SV_Target0 {return CysfOriginalEntry(P)+float4(0.125f,0,0,0);}\n'
        )
        bad = call('unreal_propose', {**native, 'experiment': experiment, 'code': wrong})
        bad_result = call(
            'unreal_validate', {**native, **hardware, 'experiment': experiment, 'variant': bad['variant']}
        )
        assert not bad_result['passed']
        if args.kind == 'material_parameters':
            from cyshaderforge.unreal_material_inputs import DEFAULT

            assert prepared['prompt']['material_context']['input_suite'] == DEFAULT
            cases = bad_result['validation']['receipt']['cases']
            assert len(cases) == 25 and all(c['passed'] for c in cases if c['input_id'] == 'default')
            assert any(not c['passed'] for c in cases if c['input_id'] == 'hdr')
        call('unreal_export', {'experiment': experiment, 'destination': str(dest / 'export')})
        dataset = call('memory_export', {'destination': str(dest / 'dataset')})
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'kind': args.kind,
            'backend': args.backend,
            'requested_adapter': args.adapter,
            'good_variant': good['variant'],
            'wrong_variant': bad['variant'],
            'good_passed': True,
            'wrong_rejected': True,
            'workload_id': good_result['validation']['workload_id'],
            'cases_per_validation': len(good_result['validation']['receipt']['cases']),
            'hardware': good_result['validation']['receipt']['hardware'],
            'memory_labels': dataset['manifest']['outcomes'],
            'scope': 'Controlled raster artifact correctness only; no general scene equivalence, cook or GPU performance measurement',
        },
    )


if __name__ == '__main__':
    main()
