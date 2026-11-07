"""Retain real shader/resource conformance evidence for one backend/device."""

import argparse
import json
from pathlib import Path
import sys
import time
from cyshaderforge.project import ROOT, write_json, digest
from cyshaderforge.tool import create_runtime
from cyshaderforge.identity import local_actor

RESOURCE_CASES = [
    'structured',
    'vectors',
    'raw',
    'typed',
    'cbuffer',
    'texture-1d',
    'texture-2d',
    'texture-3d',
    'texture-2d-array',
    'sampler',
    'numeric-float16',
    'numeric-uint16',
    'numeric-float64',
    'numeric-uint64',
    'float3',
]
GRAPHICS_CASES = ['pixel', 'vertex', 'geometry', 'hull', 'domain', 'textured', 'indexed']
from scripts.make_raster_state_demo import SCENES as STATE_SCENES

GRAPHICS_CASES += STATE_SCENES
COMPILE_CASES = ['mesh', 'amplification', 'ray-library']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], required=True)
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--case', action='append', default=[])
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data/jobs')
    parser.add_argument(
        '--conditions',
        default='Conformance qualification; identity candidates; clocks/power/thermal state and external loads uncontrolled; no performance gain claim',
    )
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination.exists():
        raise ValueError('Use a new qualification destination; existing evidence is never overwritten')
    destination.mkdir(parents=True)
    summary = {
        'schemaVersion': 1,
        'backend': args.backend,
        'adapter': args.adapter,
        'debug': args.debug,
        'scope': 'Conformance fixtures with identity candidates; no shader optimization or speedup claimed',
        'cases': [],
    }
    gpu = {'adapter': args.adapter, 'debug': args.debug}
    conditions = args.conditions
    with create_runtime(args.data_dir) as runtime:
        actor = local_actor(runtime)
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, p):
            job = runtime.submit(actor, session, op, p)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.05)
                job = runtime.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                raise RuntimeError(json.dumps(job.get('error'), ensure_ascii=False))
            return job['outputs']

        summary['capabilities'] = invoke('capabilities', {'backend': args.backend, 'adapter': args.adapter})[
            'capabilities'
        ]
        for family, names in [('resources', RESOURCE_CASES), ('graphics', GRAPHICS_CASES), ('compile', COMPILE_CASES)]:
            for name in names:
                key = family + '/' + name
                if args.case and key not in args.case and name not in args.case:
                    continue
                print(key, file=sys.stderr, flush=True)
                directory = ROOT / 'app/demo' / family / name
                project = directory / f'project.{args.backend}.cysf.json'
                exported = destination / family / name
                if family == 'compile':
                    compiled = invoke('compile', {'project': str(project), 'destination': str(exported), **gpu})
                    assert (
                        compiled['scope'] == 'compilation_only'
                        and not compiled['validated']
                        and not compiled['benchmarked']
                    )
                    summary['cases'].append(
                        {
                            'id': key,
                            'scope': 'compilation_only',
                            'artifact_sha256': digest(Path(compiled['artifact'])),
                            'report': key + '/scope.json',
                        }
                    )
                else:
                    original = invoke('run', {'project': str(project), 'conditions': conditions, **gpu})
                    root = original['experiment']
                    baseline = original['report']['variants'][0]
                    assert all(
                        c.get('oracle', {}).get('passed', False) for c in baseline['result']['validation'].values()
                    )
                    candidate = invoke(
                        'propose',
                        {
                            'experiment': root,
                            'code': (directory / 'correct.hlsl').read_text(encoding='utf8'),
                            **gpu,
                            'provider': 'conformance fixture',
                            'model': 'none',
                            'changes': 'Identity candidate; no optimization claim',
                        },
                    )
                    record = next(v for v in candidate['report']['variants'] if v['id'] == candidate['variant'])
                    assert record['status'].startswith('valid_'), record
                    wrong_rejected = None
                    if name in ('vectors', 'texture-2d', 'pixel', 'mrt', 'depth-export'):
                        code = (directory / ('pixel.hlsl' if name == 'pixel' else 'shader.hlsl')).read_text(
                            encoding='utf8'
                        )
                        wrong = (
                            (directory / 'incorrect.hlsl').read_text(encoding='utf8')
                            if name in ('mrt', 'depth-export')
                            else code.replace('.25,.5,.75,1', '.5,.5,.75,1')
                            if name == 'pixel'
                            else code.replace('*2+1', '*2+3')
                        )
                        assert code != wrong
                        result = invoke('propose', {'experiment': root, 'code': wrong, **gpu})
                        rejected = result['report']['variants'][-1]
                        wrong_rejected = (
                            rejected['status'] == 'rejected_validation' and not rejected['result']['benchmarks']
                        )
                        assert wrong_rejected
                    invoke('export', {'experiment': root, 'variant': record['id'], 'destination': str(exported)})
                    summary['cases'].append(
                        {
                            'id': key,
                            'scope': 'executed_validated_measured',
                            'baseline': baseline['id'],
                            'candidate': record['id'],
                            'status': record['status'],
                            'verified_cases': list(record['result']['validation']),
                            'incorrect_candidate_rejected_before_benchmark': wrong_rejected,
                            'report': key + '/report.json',
                            'report_sha256': digest(exported / 'report.json'),
                        }
                    )
                write_json(destination / 'qualification.json', summary)
    print(
        json.dumps({'directory': str(destination), 'cases': len(summary['cases']), 'scope': summary['scope']}, indent=2)
    )


if __name__ == '__main__':
    main()
