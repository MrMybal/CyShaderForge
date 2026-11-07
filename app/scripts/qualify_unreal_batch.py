"""Compile observed material/mesh jobs, resume, export; no scene or performance claim."""

import argparse
from pathlib import Path
import time
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge import unreal_jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--engine', default='C:/UnrealEngine/UE_5.5')
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Use a new qualification directory')
    index = ROOT / 'data/reports/unreal55/postprocess-capture/material-capture.json'
    original = digest(index)
    rows = unreal_jobs.inventory(index)['jobs']
    selected = [
        r
        for r in rows
        if r['selection']['shader_type'] == 'FPostProcessMaterialVS'
        or (
            r['selection']['shader_type'] == 'TBasePassVSFNoLightMapPolicy'
            and r['selection']['vertex_factory'] in ('FLocalVertexFactory', 'TGPUSkinVertexFactoryDefault')
        )
    ]
    assert len(selected) == 3
    dest.mkdir(parents=True)
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('Observed jobs qualification')['token'])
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

        call(
            'unreal_batch_create',
            {'source': str(index), 'job_ids': [r['id'] for r in selected], 'destination': str(dest / 'batch')},
        )
        native = {
            'batch': str(dest / 'batch'),
            'engine_root': args.engine,
            'host_project': str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'),
            'worker_timeout': 180,
        }
        partial = call('unreal_batch_run', {**native, 'max_jobs': 1})
        assert partial['counts'] == {'compiled': 1, 'pending': 2}
        completed = call('unreal_batch_run', native)
        assert completed['counts'] == {'compiled': 3}
        repeated = call('unreal_batch_run', native)
        assert all(len(r['attempts']) == 1 for r in repeated['batch']['jobs'])
        call('unreal_batch_export', {'batch': str(dest / 'batch'), 'destination': str(dest / 'export')})
    assert digest(index) == original
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'jobs': [r['selection'] for r in selected],
            'compiled': 3,
            'resume_skipped_completed': True,
            'source_index_unchanged': True,
            'source_index_sha256': original,
            'scope': 'Native compilation only; no output validation, scene or performance measurement',
        },
    )


if __name__ == '__main__':
    main()
