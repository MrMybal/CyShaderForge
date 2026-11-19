"""Verify the retained raster qualification, exports, assets and delivery identities."""

import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import xml.etree.ElementTree as ET
import psutil
from cyshaderforge import unreal, unreal_jobs
from cyshaderforge.cymcp import sdk_version
from cyshaderforge.project import ROOT, digest, write_json


def main():
    report = ROOT / 'data/reports/unreal013'
    native = ROOT / 'data/test-work/unreal013-mcp-delivery'
    for prefix, name in [
        ('test_mcp_material_batch_asset', 'mcp'),
        ('test_mcp_targeted_capture_resu', 'mcp-targets'),
        ('test_mcp_batch_export_cleanup', 'mcp-jobs'),
    ]:
        source = next(p for p in native.glob(prefix + '*') if p.is_dir())
        target = report / name
        if target.exists():
            raise ValueError('Preserve curated evidence; choose a new audit directory')
        target.mkdir()
        for directory in (
            'pending-export',
            'completed-export',
            'export',
            'resumed-export',
            'experiment-export',
            'dataset',
        ):
            if (source / directory).is_dir():
                shutil.copytree(source / directory, target / directory)
        for pattern in ('finish-*.json', 'qualification.json'):
            for file in source.glob(pattern):
                shutil.copyfile(file, target / file.name)
    plugin = ROOT / 'integrations/unreal/Host/Binaries/Win64/UnrealEditor-CyShaderForge.dll'
    plugin_hash = digest(plugin)
    qualified = report / 'qualified-build'
    qualified_hash = digest(qualified / 'UnrealEditor-CyShaderForge.dll')
    for path, sha in json.loads((qualified / 'checksums.json').read_text()).items():
        assert digest(qualified / path) == sha
    # The final native change replaces the obsolete Canvas demo; the raster executor/types are unchanged.
    for file in ('CyShaderForgeRasterReplay.cpp', 'CyShaderForgeRasterTypes.cpp', 'CyShaderForgeBridge.cpp'):
        relative = Path('Source/CyShaderForge/Private') / file
        assert digest(qualified / relative) == digest(ROOT / 'integrations/unreal/CyShaderForge' / relative)
    configurations = []
    images = 0
    datasets = 0
    for name, adapter, vendor in [('nvidia', 0, 4318), ('amd', 1, 4098)]:
        for kind in ('vertex', 'pixel', 'material'):
            directory = report / 'matrix' / f'{kind}-{name}'
            qualification = json.loads((directory / 'qualification.json').read_text())
            assert qualification['requested_adapter'] == adapter and qualification['hardware']['vendor_id'] == vendor
            assert qualification['good_passed'] and qualification['wrong_rejected']
            data = unreal.report(directory / 'export/experiment')
            records = [r for v in data['variants'] for r in v['result'].get('host_validations', [])]
            assert len(records) == 4 and all(r['receipt']['plugin_sha256'] == qualified_hash for r in records)
            images += sum(len(r['receipt']['cases']) for r in records)
            states = [r['state'] for r in records]
            assert states.count('passed') == 3 and states.count('rejected_outputs') == 1
            manifest = json.loads((directory / 'dataset/manifest.json').read_text())
            dataset = next((directory / 'dataset').glob('*.jsonl'))
            assert digest(dataset) == manifest['sha256'] and manifest['outcomes'] == {
                'compile_only': 2,
                'validated_only': 1,
                'rejected_host_validation': 1,
            }
            datasets += manifest['examples']
            configurations.append({'kind': kind, 'backend': 'D3D12', 'hardware': qualification['hardware']})
    packages = list((report / 'matrix').glob('*/export/checksums.json'))
    for name in ('mcp', 'mcp-targets', 'mcp-jobs'):
        packages.extend((report / name).glob('*/checksums.json'))
    for file in packages:
        hashes = json.loads(file.read_text())
        assert all(digest(file.parent / p) == sha for p, sha in hashes.items()), file
    for path in (
        report / 'mcp/completed-export',
        report / 'mcp-jobs/resumed-export',
        report / 'mcp-targets/resumed-export',
    ):
        unreal_jobs.inspect(path)
    material = unreal.report(report / 'mcp/experiment-export/experiment')
    assert (
        material['capture']['files'][material['capture']['material_context']['asset_file']]
        == material['capture']['material_context']['asset_sha256']
    )
    assert all(
        r['receipt']['plugin_sha256'] == plugin_hash
        for v in material['variants']
        for r in v['result'].get('host_validations', [])
    )
    from cyshaderforge.unreal_raster import verify_material_demo

    demo = report / 'material-demo-final'
    metadata = json.loads((demo / 'material-capture.json').read_text())
    assert verify_material_demo(demo, metadata)
    compute = unreal.report(report / 'compute-regression/export/experiment')
    assert compute['variants'][-1]['result']['host_validations'][-1]['state'] == 'rejected_outputs'
    previous = json.loads((ROOT / 'data/reports/unreal012/environment.json').read_text())
    engine = Path('C:/UnrealEngine/UE_5.5')
    binaries = {
        name: digest(engine / 'Engine/Binaries/Win64' / name) for name in previous['engine_binaries_at_delivery']
    }
    assert binaries == previous['engine_binaries_at_delivery']
    binaries['UnrealEditor-Renderer.dll'] = digest(engine / 'Engine/Binaries/Win64/UnrealEditor-Renderer.dll')
    write_json(
        report / 'environment.json',
        {
            'engine_build': json.loads((engine / 'Engine/Build/Build.version').read_text()),
            'engine_binaries_at_delivery': binaries,
            'recorded_engine_binaries_unchanged_from_012': True,
            'plugin_binary_sha256': plugin_hash,
            'matrix_plugin_binary_sha256': qualified_hash,
            'matrix_build_archived': True,
            'raster_executor_sources_unchanged': True,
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
    summary = {
        'version': '0.13.0',
        'cpu_tests_passed': passed('tests-cpu-delivery.xml'),
        'native_mcp_tests_passed': passed('tests-mcp-delivery.xml'),
        'raster_hardware_workload_configurations': len(configurations),
        'matrix_image_readbacks_verified': images,
        'matrix_dataset_observations': datasets,
        'export_packages_hash_verified': len(packages),
        'installed_engine_modified': False,
        'owned_editor_processes_remaining': owned,
        'unreal_vulkan_rhi_replay_qualified': False,
        'general_material_scenes_qualified': False,
        'quest_device_tested': False,
        'new_gpu_timings': False,
        'gain_claim': None,
    }
    summary.update(material_demo_passed=True, compute_regression_passed=True)
    write_json(report / 'validation-summary.json', summary)
    write_json(
        report / 'ui-smoke.json',
        {
            'method': 'CyUI --smoke-test; screenshots visually inspected',
            'interaction_buttons_tested': False,
            'screenshots': {
                name: digest(report / name) for name in ('ui-material-rejected.png', 'ui-vertex-rejected.png')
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
    ):
        files.update(ROOT.glob(pattern))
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
            'data/reports/unreal013/VALIDATION.md',
        )
    )
    files.add(plugin)
    write_json(
        report / 'source-manifest.json',
        {'version': '0.13.0', 'sha256': {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}},
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
