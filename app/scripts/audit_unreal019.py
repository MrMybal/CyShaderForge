"""Recheck the 0.19 delivery offline, without starting Unreal or changing experiments."""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from cyshaderforge import unreal
from cyshaderforge.project import ROOT, confined, digest, write_json
from cyshaderforge.unreal_runtime import verify as verify_runtime


def read(file):
    return json.loads(file.read_text(encoding='utf-8-sig'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checksums(file, root=None):
    entries = read(file)
    require(isinstance(entries, dict) and entries, f'Empty checksum manifest: {file}')
    for name, expected in entries.items():
        require(digest(confined(root or file.parent, name)) == expected, f'Changed file: {name}')
    return len(entries)


def passed(file):
    suites = list(ET.parse(file).getroot().iter('testsuite'))
    require(bool(suites), f'No test suite: {file}')
    require(
        all(int(s.get('errors', 0)) == 0 and int(s.get('failures', 0)) == 0 for s in suites), f'Failed tests: {file}'
    )
    return sum(int(s.get('tests', 0)) - int(s.get('skipped', 0)) for s in suites)


def audit(report):
    previous = read(report / 'integrity-audit.json')
    experiments = []
    for row in previous['experiments']:
        directory = confined(ROOT, row['experiment'])
        if not (directory / 'history.sqlite3').is_file():
            directory = directory / 'experiment'
        # report() opens History read-only and recomputes retained host validation evidence.
        checked = unreal.report(directory)
        require(len(checked['variants']) == row['variants'], f'Changed variant count: {directory}')
        attempts = [r for v in checked['variants'] for r in v['result'].get('host_validations', [])]
        records = [r for r in attempts if r['state'] != 'error']
        require(any(r['state'] == 'passed' for r in records), f'No positive validation: {directory}')
        require(any(r['state'] == 'rejected_outputs' for r in records), f'No rejected candidate: {directory}')
        if 'retained_validations' in row:
            require(len(records) == row['retained_validations'], f'Changed validations: {directory}')
        experiments.append(
            {
                'experiment': row['experiment'],
                'variants': len(checked['variants']),
                'retained_validations': len(records),
                'retained_errors': len(attempts) - len(records),
            }
        )

    matrix = []
    for row in previous['experiments']:
        directory = confined(ROOT, row['experiment'])
        if not directory.name.startswith('d3d12-'):
            continue
        qualification = read(directory / 'qualification.json')
        require(qualification['good_passed'] and qualification['wrong_rejected'], f'Incomplete scene: {directory}')
        require(qualification['benchmarked'] is False, f'Unexpected performance claim: {directory}')
        checksums(directory / 'export/checksums.json')
        matrix.append(
            {
                'kind': qualification['kind'],
                'adapter': qualification['requested_adapter'],
                'hardware': qualification['hardware'],
            }
        )
    require(len(matrix) == 12, 'Expected six renderer paths on each of two GPUs')

    source = report / 'source-cook-roundtrip-v5'
    qualification = read(source / 'qualification.json')
    runtime = read(source / 'runtime-qualification.json')
    require(
        qualification['correct_validated']
        and qualification['wrong_rejected']
        and qualification['override_applied_during_cook'],
        'Incomplete source Global cook proof',
    )
    require(
        runtime['cook_qualification_sha256'] == digest(source / 'qualification.json')
        and runtime['exact_selected_shader_verified']
        and runtime['game_runtime_verified'],
        'Cook/runtime proof mismatch',
    )
    devices = []
    for configuration in runtime['configurations']:
        folder = source / f"runtime-adapter-{configuration['adapter']}"
        checked = verify_runtime(folder / 'readbacks', expected_output_hash=qualification['output_hash'])
        require(
            checked['passed'] and checked['engine_version'] == qualification['engine_version'],
            'Wrong runtime engine/results',
        )
        require(configuration['proof_sha256'] == digest(folder / 'runtime-proof.json'), 'Runtime proof changed')
        for key in ('gpu', 'vendor_id', 'device_id', 'driver_version', 'backend'):
            require(checked[key] == configuration[key], f'Runtime configuration differs: {key}')
        checksums(folder / 'checksums.json')
        devices.append(configuration)
    require({c['vendor_id'] for c in devices} == {4318, 4098}, 'Missing NVIDIA/AMD runtime configuration')

    cook_contexts = []
    for name in ('source-cook-roundtrip-v5', 'source-material-cook'):
        directory = report / name
        qualification = read(directory / 'qualification.json')
        receipt = read(directory / 'candidate-cook/cook.json')
        require(
            qualification['override_applied_during_cook']
            and receipt['cook_completed']
            and receipt['required_contexts_exercised'],
            f'Incomplete audited cook: {name}',
        )
        require(
            any(
                r['context_id'] == qualification['context_id'] and r['cook'] and r['state'] == 'host_validated'
                for r in receipt['applied_overrides']
            ),
            f'Cook context absent: {name}',
        )
        for row in receipt['cooked_files']:
            require(digest(confined(directory / 'candidate-cook', row['file'])) == row['sha256'], 'Cooked file changed')
        cook_contexts.append(qualification['context_id'])
        checksums(directory / 'export/checksums.json')

    versions = []
    for version in ('5.5', '5.6', '5.7', '5.8'):
        value = read(report / 'versions-final' / version / 'qualification.json')
        require(
            value['captured_and_compiled'] and value['foreign_build_rejected_before_deserialization'],
            f'Incomplete installed-engine qualification: {version}',
        )
        versions.append(value['engine_version'])
    phases = read(report / 'capture-phases/qualification.json')
    require(
        phases['before_strip_capture_verified'] and phases['active_cook_overrides_exercised'] == 2,
        'Capture phase normalization not qualified',
    )
    native_files = sum(checksums(file) for file in sorted(report.glob('build-*/checksums.json')))
    packaged_files = checksums(source / 'packaged/checksums.json')
    source_files = checksums(report / 'source-manifest.json', ROOT)
    return {
        'version': '0.19.0',
        'all_verified': True,
        'verification': 'offline from retained evidence; no new GPU run',
        'experiments': experiments,
        'renderer_configurations': matrix,
        'runtime_configurations': devices,
        'audited_cook_contexts': cook_contexts,
        'installed_engine_compilers': versions,
        'cpu_tests_passed': passed(report / 'tests-cpu-delivery.xml'),
        'final_contract_tests_passed': passed(report / 'tests-final-contracts.xml'),
        'mcp_test_runs_passed': sum(
            passed(report / name) for name in ('tests-mcp-final.xml', 'tests-mcp-unified.xml', 'tests-mcp-release2.xml')
        ),
        'native_archive_files_checked': native_files,
        'packaged_files_checked': packaged_files,
        'source_files_checked': source_files,
        'general_scene_equivalence_claimed': False,
        'specialized_shader_maps_qualified': False,
        'unreal_vulkan_rhi_qualified': False,
        'intel_device_tested': False,
        'quest_device_tested': False,
        'benchmarked': False,
        'gain_claim': None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT / 'data/reports/unreal019')
    parser.add_argument('--output', type=Path, help='Optional new receipt; existing files are never overwritten')
    args = parser.parse_args()
    if args.output and args.output.exists():
        raise ValueError('Choose a new audit receipt; preserve earlier evidence')
    result = audit(args.report.resolve())
    if args.output:
        write_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
