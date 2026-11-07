"""Retain mesh replay proof with final environment and complete immutable graphs."""

import argparse
import json
from pathlib import Path
from cyshaderforge.backend import create_backend
from cyshaderforge.experiment import export_variant, verify_experiment
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from scripts.make_mesh_demo import SCENES


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pytest-root', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], required=True)
    parser.add_argument('--adapter', type=int, required=True)
    parser.add_argument('--debug', action='store_true')
    args = parser.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Choose a new evidence destination')
    backend = create_backend(args.backend, adapter=args.adapter, debug=args.debug)
    current = backend.environment()
    cases = []
    reports = list(args.pytest_root.glob('test_real_mesh*/export/report.json'))
    assert len(reports) == len(SCENES), len(reports)
    for report in sorted(reports):
        data = json.loads(report.read_text(encoding='utf8'))
        assert data['environment'] == current
        receipt = json.loads((report.parent / 'integration-result.json').read_text(encoding='utf8'))
        variant = next(v for v in data['variants'] if v['id'] == receipt['variant'])
        assert variant['status'].startswith('valid_') and variant['result']['benchmarks']
        assert all(
            c['passed'] and c['oracle']['passed'] and c['threads'] == [16, 1, 1]
            for c in variant['result']['validation'].values()
        )
        with History(report.parent / 'experiment', writable=False) as history:
            verify_experiment(history, backend)
        name = data['project']['name'].removeprefix('Mesh replay ')
        target = dest / name
        export_variant(report.parent / 'experiment', target, receipt['variant'])
        rejected = [v for v in data['variants'] if v['status'].startswith('rejected_')]
        assert all(not v['result']['benchmarks'] for v in rejected)
        for measurement in (target / 'experiment').glob('variants/*/benchmark/**/measurement.json'):
            m = json.loads(measurement.read_text(encoding='utf8'))
            assert not m.get('validation_errors', []) and m['validation']['passed']
        cases.append(
            {
                'id': name,
                'report': name + '/report.json',
                'sha256': digest(target / 'report.json'),
                'verified_cases': list(variant['result']['validation']),
                'verified_outputs': list(next(iter(variant['result']['validation'].values()))['outputs']),
                'incorrect_variants_rejected_before_benchmark': sum(
                    v['status'] == 'rejected_validation' for v in rejected
                ),
                'incompatible_variants_rejected_before_benchmark': sum(
                    v['status'] == 'rejected_error' for v in rejected
                ),
            }
        )
    negative = None
    for report in args.pytest_root.glob('test_mesh_rejects*/export/report.json'):
        data = json.loads(report.read_text(encoding='utf8'))
        assert data['environment'] == current
        with History(report.parent / 'experiment', writable=False) as history:
            verify_experiment(history, backend)
        target = dest / 'negative-contract'
        export_variant(report.parent / 'experiment', target)
        rejected = [v for v in data['variants'] if v['status'].startswith('rejected_')]
        assert rejected and all(v['status'] == 'rejected_error' and not v['result']['benchmarks'] for v in rejected)
        negative = {
            'report': 'negative-contract/report.json',
            'sha256': digest(target / 'report.json'),
            'rejected_before_benchmark': len(rejected),
        }
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'application_version': '0.5.0',
            'scope': 'Mesh/task conformance; numthreads 32->16 candidates, CPU oracles; no general speedup claim',
            'backend': args.backend,
            'adapter': args.adapter,
            'environment': current,
            'cases': cases,
            'negative_contract': negative,
        },
    )
    print(dest)


if __name__ == '__main__':
    main()
