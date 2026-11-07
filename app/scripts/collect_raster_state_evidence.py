"""Retain verified real-GPU pytest exports without rerunning or changing measurements."""

import argparse
import json
from pathlib import Path
from cyshaderforge.backend import create_backend
from cyshaderforge.experiment import export_variant, verify_experiment
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from scripts.make_raster_state_demo import SCENES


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
        raise ValueError('Evidence destination must be new')
    backend = create_backend(args.backend, adapter=args.adapter, debug=args.debug)
    current = backend.environment()
    cases = []
    reports = list(args.pytest_root.glob('test_real_offscreen*/export/report.json'))
    assert len(reports) == 7 + len(SCENES), f'Expected complete raster suite, got {len(reports)}'
    for report in sorted(reports):
        data = json.loads(report.read_text(encoding='utf8'))
        env = data['environment']
        for key in ('implementation_sha256', 'worker_sha256', 'hardware', 'debug_layer'):
            assert env[key] == current[key], f'{report}: stale or mismatched {key}'
        with History(report.parent / 'experiment', writable=False) as history:
            verify_experiment(history, backend)
        receipt = json.loads((report.parent / 'integration-result.json').read_text(encoding='utf8'))
        variant = next(v for v in data['variants'] if v['id'] == receipt['variant'])
        assert variant['status'].startswith('valid_') and variant['result']['benchmarks']
        assert all(c['passed'] and c['oracle']['passed'] for c in variant['result']['validation'].values())
        name = data['project']['name'].removeprefix('Offscreen ').removeprefix('Raster state ')
        path = dest / name
        export_variant(report.parent / 'experiment', path, receipt['variant'])
        rejected = [v for v in data['variants'] if v['status'] == 'rejected_validation']
        assert all(not v['result']['benchmarks'] for v in rejected)
        measurements = list((path / 'experiment').glob('variants/*/benchmark/**/measurement.json'))
        for measurement in measurements:
            m = json.loads(measurement.read_text(encoding='utf8'))
            assert not m.get('validation_errors', [])
            assert m['validation']['passed'] and m['samples_us']
        cases.append(
            {
                'id': name,
                'report': name + '/report.json',
                'sha256': digest(path / 'report.json'),
                'verified_outputs': list(variant['result']['validation']['frame']['outputs']),
                'verified_cases': list(variant['result']['validation']),
                'measurement_count': len(measurements),
                'incorrect_variants_rejected_before_benchmark': len(rejected),
            }
        )
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'scope': 'Raster conformance with CPU oracles and identity candidates; no speedup or game frame claim',
            'backend': args.backend,
            'adapter': args.adapter,
            'environment': current,
            'cases': cases,
        },
    )
    print(dest)


if __name__ == '__main__':
    main()
