"""Copy and verify 0.7 proof bundles; never rewrite retained histories or identities."""

import argparse
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.history import History, VALID
from cyshaderforge.experiment import verify_experiment
from cyshaderforge.backend import create_backend
from cyshaderforge.pipeline import RAY_STAGES


def verify(folder, environment):
    report = json.loads((folder / 'report.json').read_text(encoding='utf8'))
    assert report['environment'] == environment, 'Environment changed since qualification'
    for file, sha in json.loads((folder / 'checksums.json').read_text(encoding='utf8')).items():
        assert digest(folder / file) == sha, file
    with History(folder / 'experiment', writable=False) as history:
        verify_experiment(history, SimpleNamespace(environment=lambda: environment))
        for variant in history.variants():
            if variant['status'] in VALID:
                compiled = variant['result']['compilation']
                for item in [compiled, *compiled.get('pipeline', {}).get('stages', {}).values()]:
                    assert digest(Path(item['artifact'])) == item['sha256']
    for file in (folder / 'experiment').glob('variants/*/benchmark/**/measurement.json'):
        m = json.loads(file.read_text(encoding='utf8'))
        assert m['validation']['passed'] and not m.get('validation_errors', [])
        assert m['dispatch_kind'] == 'rays' and m['threads'] == [0, 0, 0]
    return report


def collect(args):
    if args.destination.exists():
        raise ValueError('Choose a new proof destination')
    backend = create_backend(args.backend, adapter=args.adapter, debug=True)
    environment = backend.environment()
    cases = []
    for file in sorted(args.pytest_root.glob('test_real_ray_cycle*/qualification.json')):
        q = json.loads(file.read_text(encoding='utf8'))
        stage = q['stage']
        assert stage in RAY_STAGES
        original = Path(q['export'])
        report = verify(original, environment)
        target = args.destination / stage
        shutil.copytree(original, target)
        verify(target, environment)
        valid = [v for v in report['variants'] if v['status'] in VALID]
        invalid = [v for v in report['variants'] if v['status'] == 'rejected_validation']
        assert len(valid) == 2 and len(invalid) == 1 and not invalid[0]['result']['benchmarks']
        assert all(
            len(v['result']['validation']) == 6
            and all(c['oracle']['passed'] for c in v['result']['validation'].values())
            for v in valid
        )
        cases.append(
            {
                'stage': stage,
                'report': stage + '/report.json',
                'sha256': digest(target / 'report.json'),
                'case_ids': q['case_ids'],
                'statuses': [v['status'] for v in report['variants']],
                'measurements': q['measurement_count'],
            }
        )
    assert {c['stage'] for c in cases} == set(RAY_STAGES)
    write_json(
        args.destination / 'qualification.json',
        {
            'application_version': '0.7.0',
            'backend': args.backend,
            'adapter': args.adapter,
            'environment': environment,
            'cases': cases,
            'scope': 'Conformance with CPU oracles, equivalent candidates and deliberately incorrect selected shaders; no speedup claim',
        },
    )
    print(args.destination)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--backend', choices=['d3d12', 'vulkan'], required=True)
    p.add_argument('--adapter', type=int, required=True)
    p.add_argument('--pytest-root', type=Path, required=True)
    p.add_argument('--destination', type=Path, required=True)
    collect(p.parse_args())
