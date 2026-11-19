"""Audit immutable Material input evidence, native regressions and delivery identities."""

import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import xml.etree.ElementTree as ET
import psutil
from cyshaderforge import unreal, unreal_jobs, unreal_material_inputs as inputs
from cyshaderforge.cymcp import sdk_version
from cyshaderforge.project import ROOT, digest, write_json, confined


def main():
    report = ROOT / 'data/reports/unreal014'
    native = ROOT / 'data/test-work/unreal014-mcp-delivery'
    for prefix, name, adapter in [
        ('test_mcp_parameterized_materia', 'mcp-parameters-nvidia', 0),
        ('test_mcp_parameterized_materia', 'mcp-parameters-amd', 1),
        ('test_mcp_material_batch_asset', 'mcp-constant', None),
    ]:
        source = next(
            p
            for p in native.glob(prefix + '*')
            if p.is_dir()
            and (p / 'qualification.json').is_file()
            and (adapter is None or json.loads((p / 'qualification.json').read_text())['requested_adapter'] == adapter)
        )
        target = report / name
        if target.exists():
            raise ValueError('Preserve curated evidence; choose a new audit directory')
        target.mkdir()
        for directory in ('pending-export', 'completed-export', 'experiment-export', 'dataset'):
            shutil.copytree(source / directory, target / directory)
        for pattern in ('finish-*.json', 'qualification.json'):
            for file in source.glob(pattern):
                shutil.copyfile(file, target / file.name)
        assert unreal_jobs.inspect(target / 'pending-export')['counts'] == {'pending': 1}
        assert unreal_jobs.inspect(target / 'completed-export')['counts'] == {'compiled': 1}
    plugin = ROOT / 'integrations/unreal/Host/Binaries/Win64/UnrealEditor-CyShaderForge.dll'
    plugin_hash = digest(plugin)
    qualified = report / 'qualified-build'
    if qualified.exists():
        raise ValueError('Preserve qualified build')
    qualified.mkdir()
    shutil.copyfile(plugin, qualified / plugin.name)
    source = ROOT / 'integrations/unreal/CyShaderForge'
    for name in ('Source', 'Shaders'):
        shutil.copytree(source / name, qualified / name)
    shutil.copyfile(source / 'CyShaderForge.uplugin', qualified / 'CyShaderForge.uplugin')
    write_json(
        qualified / 'checksums.json',
        {f.relative_to(qualified).as_posix(): digest(f) for f in qualified.rglob('*') if f.is_file()},
    )
    initial = report / 'initial-qualified-build'
    initial_hash = digest(initial / plugin.name)
    for name, sha in json.loads((initial / 'checksums.json').read_text()).items():
        assert digest(confined(initial, name)) == sha
    configurations = []
    image_readbacks = 0
    buffer_readbacks = 0
    packages = []
    observations = 0
    runs = [
        ('material-parameters-nvidia-v2', 'export/experiment', inputs.WORKLOAD, 4318, 25),
        ('material-parameters-amd', 'export/experiment', inputs.WORKLOAD, 4098, 25),
        ('mcp-parameters-nvidia', 'experiment-export/experiment', inputs.WORKLOAD, 4318, 15),
        ('mcp-parameters-amd', 'experiment-export/experiment', inputs.WORKLOAD, 4098, 15),
        ('mcp-constant', 'experiment-export/experiment', 'controlled_material_v1', 4098, 5),
        ('pixel-regression', 'export/experiment', 'controlled_pixel_v1', 4318, 5),
        ('compute-regression', 'export/experiment', 'controlled_global_v1', 4318, 7),
    ]
    for name, experiment, workload, vendor, cases_per_validation in runs:
        directory = report / name
        data = unreal.report(directory / experiment)
        records = [r for v in data['variants'] for r in v['result'].get('host_validations', [])]
        expected_plugin = initial_hash if name.startswith('material-parameters') else plugin_hash
        assert len(records) == 4 and all(r['receipt']['plugin_sha256'] == expected_plugin for r in records)
        assert all(
            r['workload_id'] == workload
            and r['receipt']['hardware']['vendor_id'] == vendor
            and len(r['receipt']['cases']) == cases_per_validation
            for r in records
        )
        assert [r['state'] for r in records].count('passed') == 3 and [r['state'] for r in records].count(
            'rejected_outputs'
        ) == 1
        assert data['gain_claim'] is None
        count = sum(len(r['receipt']['cases']) for r in records)
        if workload == 'controlled_global_v1':
            buffer_readbacks += count
        else:
            image_readbacks += count
        if workload == inputs.WORKLOAD:
            suite = data['capture']['material_context']['input_suite']
            inputs.validate(suite)
            if name.startswith('material-parameters'):
                assert suite == inputs.DEFAULT
            if name.startswith('mcp-parameters'):
                assert suite == json.loads((ROOT / 'examples/unreal/material-inputs.v1.json').read_text())
                assert all(r['receipt']['oracle_quantization'] == inputs.QUANTIZATION for r in records)
            wrong = next(r for r in records if r['state'] == 'rejected_outputs')['receipt']['cases']
            assert all(c['passed'] for c in wrong if c['input_id'] == 'default')
            assert any(not c['passed'] for c in wrong if c['input_id'] != 'default')
        manifest = json.loads((directory / 'dataset/manifest.json').read_text())
        dataset = next((directory / 'dataset').glob('*.jsonl'))
        assert digest(dataset) == manifest['sha256']
        assert manifest['outcomes'] == {'compile_only': 2, 'validated_only': 1, 'rejected_host_validation': 1}
        examples = [json.loads(line) for line in dataset.read_text(encoding='utf8').splitlines()]
        assert len(examples) == manifest['examples'] == 4
        if workload == inputs.WORKLOAD:
            assert all(e['capture']['material_context']['input_suite'] == suite for e in examples)
        observations += len(examples)
        configurations.append(
            {
                'run': name,
                'workload': workload,
                'hardware': records[0]['receipt']['hardware'],
                'cases_per_validation': cases_per_validation,
            }
        )
        packages.extend(directory.glob('*/checksums.json'))
    for file in packages:
        assert all(digest(confined(file.parent, name)) == sha for name, sha in json.loads(file.read_text()).items()), (
            file
        )
    previous = json.loads((ROOT / 'data/reports/unreal013/environment.json').read_text())
    engine = Path('C:/UnrealEngine/UE_5.5')
    binaries = {
        name: digest(engine / 'Engine/Binaries/Win64' / name) for name in previous['engine_binaries_at_delivery']
    }
    assert binaries == previous['engine_binaries_at_delivery']
    archived = ROOT / 'data/reports/unreal013/delivery-binaries/UnrealEditor-CyShaderForge.dll'
    assert digest(archived) == previous['plugin_binary_sha256']
    write_json(
        report / 'environment.json',
        {
            'engine_build': json.loads((engine / 'Engine/Build/Build.version').read_text()),
            'engine_binaries_at_delivery': binaries,
            'installed_engine_modified': False,
            'plugin_binary_sha256': plugin_hash,
            'qualified_build_archived': True,
            'initial_default_build_sha256': initial_hash,
            'previous_013_delivery_binary_retained': True,
            'python': platform.python_version(),
            'os': platform.platform(),
            'cyshaderforge': importlib.metadata.version('cyshaderforge'),
            'cymcpsdk': sdk_version(),
            'configurations': configurations,
        },
    )

    def passed(file):
        suites = ET.parse(report / file).getroot().findall('testsuite')
        assert suites
        assert all(int(s.get('errors', '0')) == 0 and int(s.get('failures', '0')) == 0 for s in suites)
        return sum(int(s.get('tests', '0')) - int(s.get('skipped', '0')) for s in suites)

    owned = []
    for process in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if process.info['name'] == 'UnrealEditor-Cmd.exe' and str(
                ROOT / 'integrations/unreal/Host'
            ).lower().replace('\\', '/') in ' '.join(process.info['cmdline'] or []).lower().replace('\\', '/'):
                owned.append(process.info['pid'])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    assert not owned, owned
    assert importlib.metadata.version('cyshaderforge') == '0.14.0'
    assert image_readbacks == 360 and buffer_readbacks == 28
    summary = {
        'version': '0.14.0',
        'cpu_tests_passed': passed('tests-cpu-delivery.xml'),
        'native_mcp_tests_passed': passed('tests-mcp-delivery.xml'),
        'parameterized_hardware_configurations': 2,
        'parameterized_default_image_readbacks_verified': 200,
        'parameterized_custom_image_readbacks_verified': 120,
        'total_image_readbacks_verified': image_readbacks,
        'compute_buffer_readbacks_verified': buffer_readbacks,
        'dataset_observations': observations,
        'export_packages_hash_verified': len(packages),
        'installed_engine_modified': False,
        'owned_editor_processes_remaining': owned,
        'general_material_textures_qualified': False,
        'general_material_scenes_qualified': False,
        'unreal_vulkan_rhi_replay_qualified': False,
        'quest_device_tested': False,
        'new_gpu_timings': False,
        'gain_claim': None,
    }
    write_json(report / 'validation-summary.json', summary)
    write_json(
        report / 'ui-smoke.json',
        {
            'method': 'CyUI --smoke-test; screenshots visually inspected',
            'interaction_buttons_tested': False,
            'screenshots': {
                name: digest(report / name)
                for name in ('ui-hdr-rejected.png', 'ui-default-passes-but-variant-rejected.png')
            },
        },
    )
    files = set()
    for pattern in (
        'app/cyshaderforge/*.py',
        'app/cyshaderforge/*.json',
        'app/cyshaderforge/schemas/*.json',
        'app/scripts/*.py',
        'app/tests/test_unreal*.py',
        'app/docs/UNREAL*.md',
        'integrations/unreal/CyShaderForge/Source/**/*.cpp',
        'integrations/unreal/CyShaderForge/Source/**/*.h',
        'integrations/unreal/CyShaderForge/Source/**/*.cs',
        'integrations/unreal/CyShaderForge/Shaders/**/*.usf',
        'integrations/unreal/Host/Source/**/*.cs',
        'examples/unreal/*',
    ):
        files.update(p for p in ROOT.glob(pattern) if p.is_file())
    files.update(
        ROOT / p
        for p in (
            'app/desktop.py',
            'app/tool.py',
            'app/cysf.py',
            'pyproject.toml',
            'README.md',
            'app/docs/SUPPORT_MATRIX.md',
            'integrations/unreal/build.ps1',
            'integrations/unreal/CyShaderForge/CyShaderForge.uplugin',
            'integrations/unreal/Host/ShaderForgeHost.uproject',
            'integrations/unreal/Host/Config/DefaultEngine.ini',
            'data/reports/unreal014/VALIDATION.md',
        )
    )
    files.add(plugin)
    write_json(
        report / 'source-manifest.json',
        {'version': '0.14.0', 'sha256': {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}},
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
