"""Explicit cross-target native compilation. No RHI execution or timing gain claim."""

import argparse
from pathlib import Path
import json
import time
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge import unreal_jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument(
        '--selection-file', type=Path, help='Explicit positive controls; default desktop compute/graphics targets'
    )
    parser.add_argument(
        '--capture-index',
        type=Path,
        help='Reuse an existing immutable native capture index in a new qualification directory',
    )
    parser.add_argument('--engine', default='C:/UnrealEngine/UE_5.5')
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Use a new qualification directory')
    selections = json.loads((args.selection_file or ROOT / 'examples/unreal-selection/selection.json').read_text())[
        'selections'
    ]
    if not args.selection_file:
        selections += [
            {'shader_type': 'FWriteToSliceGS', 'permutation': 0, 'shader_format': f}
            for f in ('PCD3D_SM6', 'SF_VULKAN_SM6')
        ]
    expected = len(selections)
    # Invalid type/permutation/format are explicit negative capture controls, never performance observations.
    selections += [
        {'shader_type': 'CysfUnknownShader', 'permutation': 0, 'shader_format': 'PCD3D_SM6'},
        {'shader_type': 'FCysfSmokeCS', 'permutation': 999, 'shader_format': 'PCD3D_SM6'},
        {'shader_type': 'FCysfSmokeCS', 'permutation': 0, 'shader_format': 'CYSF_UNKNOWN_FORMAT'},
    ]
    dest.mkdir(parents=True)
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Targeted compiler qualification')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(operation, p):
            print(operation, flush=True)
            job = runtime.submit(actor, session, operation, p)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = runtime.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        native = {
            'engine_root': args.engine,
            'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
            'worker_timeout': 90,
        }
        captured = (
            {'index': str(args.capture_index.resolve())}
            if args.capture_index
            else call(
                'unreal_capture_set', {**native, 'selections': selections, 'destination': str(dest / 'selection')}
            )
        )
        inventory = call('unreal_jobs', {'source': captured['index']})
        write_json(dest / 'inventory.json', inventory)
        assert inventory['total'] == expected and len(inventory['errors']) == 3, inventory['errors']
        original = digest(Path(captured['index']))
        call(
            'unreal_batch_create',
            {
                'source': captured['index'],
                'job_ids': [r['id'] for r in inventory['jobs']],
                'destination': str(dest / 'batch'),
            },
        )
        partial = call('unreal_batch_run', {**native, 'batch': str(dest / 'batch'), 'max_jobs': 1})
        assert partial['counts'] == ({'compiled': 1, 'pending': expected - 1} if expected > 1 else {'compiled': 1})
        call('unreal_batch_export', {'batch': str(dest / 'batch'), 'destination': str(dest / 'partial-export')})
        # Resume the exported snapshot, demonstrating independence from the source folder.
        completed = call('unreal_batch_run', {**native, 'batch': str(dest / 'partial-export')})
        assert completed['counts'] == {'compiled': expected}, completed['counts']
        repeated = call('unreal_batch_run', {**native, 'batch': str(dest / 'partial-export')})
        assert all(len(r['attempts']) == 1 for r in repeated['batch']['jobs'])
        call('unreal_batch_export', {'batch': str(dest / 'partial-export'), 'destination': str(dest / 'export')})
    assert digest(Path(captured['index'])) == original
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'engine_version': inventory['engine_version'],
            'jobs': [r['selection'] for r in inventory['jobs']],
            'captured': expected,
            'compiled': expected,
            'negative_capture_controls': 3,
            'resume_skipped_completed': True,
            'source_index_unchanged': True,
            'coverage': completed['coverage'],
            'scope': 'Native compilation with NullRHI; no GPU execution, performance measurement or gain claim',
        },
    )


if __name__ == '__main__':
    main()
