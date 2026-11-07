"""Retain complete 0.8 shader-table/index conformance graphs without rewriting identities."""

import argparse
import json
import shutil
from pathlib import Path
from cyshaderforge.project import digest, write_json
from cyshaderforge.backend import create_backend
from qualify_ray_pipelines import verify
from make_ray_scene_demo import SCENES

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--backend', required=True, choices=['d3d12', 'vulkan'])
    p.add_argument('--adapter', required=True, type=int)
    p.add_argument('--pytest-root', required=True, type=Path)
    p.add_argument('--destination', required=True, type=Path)
    args = p.parse_args()
    if args.destination.exists():
        raise ValueError('Choose a new proof destination')
    environment = create_backend(args.backend, adapter=args.adapter, debug=True).environment()
    cases = []
    for file in sorted(args.pytest_root.glob('test_real_ray_scene_cycle*/qualification.json')):
        q = json.loads(file.read_text(encoding='utf8'))
        name = q['name']
        assert name in SCENES
        source = Path(q['export'])
        report = verify(source, environment)
        target = args.destination / name
        shutil.copytree(source, target)
        verify(target, environment)
        assert len(report['variants']) == (4 if name == 'record-data' else 3)
        assert [v['status'] for v in report['variants']].count('rejected_validation') == 1
        assert [v['status'] for v in report['variants']].count('rejected_error') == (1 if name == 'record-data' else 0)
        for v in report['variants']:
            if v['status'].startswith('rejected'):
                assert not v['result']['benchmarks']
            if v['status'].startswith('valid_'):
                assert v['status'] != 'valid_improved' and v['result']['binary_identical_to_reference']
                assert all(c['passed'] and c['oracle']['passed'] for c in v['result']['validation'].values())
        cases.append(
            {
                'id': name,
                'report': name + '/report.json',
                'sha256': digest(target / 'report.json'),
                'case_ids': q['cases'],
                'statuses': q['statuses'],
            }
        )
    assert {c['id'] for c in cases} == set(SCENES)
    write_json(
        args.destination / 'qualification.json',
        {
            'application_version': '0.8.0',
            'backend': args.backend,
            'adapter': args.adapter,
            'environment': environment,
            'cases': cases,
            'scope': 'Conformance with CPU triangle oracles, equivalent binaries, numerical errors and local-record ABI errors; no speedup claim',
        },
    )
    print(args.destination)
