"""Retain completed pytest exports; never rewrite captured environments or timings."""

import argparse
import json
from pathlib import Path
import shutil
from cyshaderforge.project import ROOT, digest, write_json
from cyshaderforge.experiment import export_variant
from cyshaderforge.backend import create_backend


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--pytest-root', type=Path, required=True)
    p.add_argument('--backend', choices=['d3d12', 'vulkan'], required=True)
    p.add_argument('--adapter', type=int, required=True)
    p.add_argument('--destination', type=Path, required=True)
    args = p.parse_args()
    dest = args.destination.resolve()
    if dest.exists():
        raise ValueError('Evidence destination already exists')
    current = create_backend(args.backend, adapter=args.adapter).environment()
    items = []
    for report in sorted(args.pytest_root.glob('test_*/export/report.json')):
        if not report.parent.parent.name.startswith(('test_extended_resources', 'test_real_offscreen_shader')):
            continue
        data = json.loads(report.read_text(encoding='utf8'))
        env = data['environment']
        if data['project']['backend'] != args.backend:
            raise ValueError('Backend mismatch in test evidence')
        for key in ('implementation_sha256', 'worker_sha256'):
            if env[key] != current[key]:
                raise ValueError(f'{report}: evidence does not match final {key}')
        name = data['project']['name']
        family = 'graphics' if name.startswith('Offscreen ') else 'resources'
        name = name.removeprefix('Offscreen ')
        receipt = json.loads((report.parent / 'integration-result.json').read_text(encoding='utf8'))
        export_variant(report.parent / 'experiment', dest / family / name, receipt['variant'])
        items.append(
            {
                'id': family + '/' + name,
                'scope': 'executed_validated_measured',
                'report': family + '/' + name + '/report.json',
                'report_sha256': digest(dest / family / name / 'report.json'),
            }
        )
    for scope in sorted(args.pytest_root.glob('test_compile_only*/compiled/scope.json')):
        env = json.loads(scope.read_text(encoding='utf8'))['environment']
        if (
            env['implementation_sha256'] != current['implementation_sha256']
            or env['worker_sha256'] != current['worker_sha256']
        ):
            raise ValueError('Compiler fixture evidence has stale environment')
        project = json.loads((scope.parent / 'project/project.cysf.json').read_text())
        name = project['name'].removesuffix(' compilation only')
        target = dest / 'compile' / name
        shutil.copytree(scope.parent, target)
        items.append(
            {
                'id': 'compile/' + name,
                'scope': 'compilation_only',
                'report': 'compile/' + name + '/scope.json',
                'report_sha256': digest(target / 'scope.json'),
            }
        )
    assert len(items) == 25, f'Expected 15 resource, 7 raster and 3 compilation fixtures, found {len(items)}'
    for database in args.pytest_root.glob('test_raster_rejects*/runtime/Workspaces/*/*/experiment/history.sqlite3'):
        export_variant(database.parent, dest / 'negative-raster-contract')
    write_json(
        dest / 'qualification.json',
        {
            'schemaVersion': 1,
            'backend': args.backend,
            'adapter': args.adapter,
            'inspection_environment': current,
            'scope': 'Retained conformance test exports. Identity candidates; no optimization or gain claimed. Individual reports preserve the measured environments and debug settings.',
            'cases': items,
        },
    )
    print(dest)


if __name__ == '__main__':
    main()
