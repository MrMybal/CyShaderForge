"""Audit texture resources, shader readbacks, MCP lifecycle and delivery identities."""

import base64
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import xml.etree.ElementTree as ET
import psutil
from cyshaderforge import unreal, unreal_jobs, unreal_material_texture as texture
from cyshaderforge.cymcp import sdk_version
from cyshaderforge.project import ROOT, confined, digest, write_json


def main():
    report = ROOT / 'data/reports/unreal015'
    native = ROOT / 'data/test-work/unreal015-mcp-delivery'

    def passed(file):
        suites = ET.parse(report / file).getroot().findall('testsuite')
        assert suites
        assert all(int(s.get('errors', '0')) == 0 and int(s.get('failures', '0')) == 0 for s in suites)
        return sum(int(s.get('tests', '0')) - int(s.get('skipped', '0')) for s in suites)

    cpu = passed('tests-cpu-delivery.xml')
    mcp = passed('tests-mcp-delivery.xml')
    assert cpu == 167 and mcp == 2
    for prefix, name in [
        ('test_mcp_textured_material_dep', 'mcp-texture'),
        ('test_mcp_parameterized_materia', 'mcp-parameters'),
    ]:
        source = next(p for p in native.glob(prefix + '*') if p.is_dir())
        target = report / name
        if target.exists():
            raise ValueError('Preserve curated proof directories')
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
        raise ValueError('Preserve qualified build archive')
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
    configurations = []
    images = 0
    observations = 0
    packages = []
    embedded_resources = 0
    for name, experiment, workload, vendor, count in [
        ('texture-nvidia-v2', 'export/experiment', texture.WORKLOAD, 4318, 20),
        ('texture-amd', 'export/experiment', texture.WORKLOAD, 4098, 20),
        ('mcp-texture', 'experiment-export/experiment', texture.WORKLOAD, 4098, 15),
        ('mcp-parameters', 'experiment-export/experiment', 'controlled_material_parameters_v1', 4098, 15),
    ]:
        directory = report / name
        data = unreal.report(directory / experiment)
        records = [r for v in data['variants'] for r in v['result'].get('host_validations', [])]
        assert len(records) == 4 and all(r['receipt']['plugin_sha256'] == plugin_hash for r in records)
        assert all(
            r['workload_id'] == workload
            and r['receipt']['hardware']['vendor_id'] == vendor
            and len(r['receipt']['cases']) == count
            for r in records
        )
        assert [r['state'] for r in records].count('passed') == 3 and [r['state'] for r in records].count(
            'rejected_outputs'
        ) == 1
        images += sum(len(r['receipt']['cases']) for r in records)
        if workload == texture.WORKLOAD:
            root = directory / experiment / 'capture'
            resources = texture.resources(root, data['capture']['material_context'])
            assert set(resources) == {'a', 'b'}
            if name.startswith('texture-'):
                assert data['capture']['material_context']['input_suite'] == texture.DEFAULT
            if name == 'mcp-texture':
                assert data['capture']['material_context']['input_suite'] == json.loads(
                    (ROOT / 'examples/unreal/material-texture-inputs.v1.json').read_text()
                )
            bindings = data['variants'][0]['result']['compilation']['bindings']
            assert bindings['Material'] == {'buffer': 1, 'base': 0, 'size': 0, 'type': 1}
            assert bindings['CysfInvExtent'] == {'buffer': 0, 'base': 0, 'size': 8, 'type': 0}
            assert bindings['CysfUVTransform'] == {'buffer': 0, 'base': 16, 'size': 16, 'type': 0}
        manifest = json.loads((directory / 'dataset/manifest.json').read_text())
        dataset = next((directory / 'dataset').glob('*.jsonl'))
        assert digest(dataset) == manifest['sha256'] and manifest['outcomes'] == {
            'compile_only': 2,
            'validated_only': 1,
            'rejected_host_validation': 1,
        }
        examples = [json.loads(line) for line in dataset.read_text(encoding='utf8').splitlines()]
        assert len(examples) == manifest['examples'] == 4
        if workload == texture.WORKLOAD:
            for example in examples:
                assert (
                    example['capture']['material_context'] == data['capture']['material_context']
                    and len(example['resource_inputs']) == 2
                )
                for resource in example['resource_inputs']:
                    raw = base64.b64decode(resource['texels_base64'], validate=True)
                    assert hashlib.sha256(raw).hexdigest() == resource['texels_sha256']
                    assert len(raw) == resource['width'] * resource['height'] * 8
                    embedded_resources += 1
        observations += len(examples)
        packages.extend(directory.glob('*/checksums.json'))
        configurations.append(
            {
                'run': name,
                'workload': workload,
                'cases_per_validation': count,
                'hardware': records[0]['receipt']['hardware'],
            }
        )
    for file in packages:
        assert all(digest(confined(file.parent, name)) == sha for name, sha in json.loads(file.read_text()).items()), (
            file
        )
    previous = json.loads((ROOT / 'data/reports/unreal014/environment.json').read_text())
    engine = Path('C:/UnrealEngine/UE_5.5')
    binaries = {
        name: digest(engine / 'Engine/Binaries/Win64' / name) for name in previous['engine_binaries_at_delivery']
    }
    assert binaries == previous['engine_binaries_at_delivery']
    assert (
        digest(ROOT / 'data/reports/unreal014/qualified-build/UnrealEditor-CyShaderForge.dll')
        == previous['plugin_binary_sha256']
    )
    # Historical exports remain readable; these are not executions with the new DLL.
    for name in ('material-parameters-nvidia-v2', 'material-parameters-amd'):
        unreal.report(ROOT / 'data/reports/unreal014' / name / 'export/experiment')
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
    assert (
        importlib.metadata.version('cyshaderforge') == '0.15.0'
        and images == 280
        and observations == 16
        and embedded_resources == 24
    )
    write_json(
        report / 'environment.json',
        {
            'engine_build': json.loads((engine / 'Engine/Build/Build.version').read_text()),
            'engine_binaries_at_delivery': binaries,
            'installed_engine_modified': False,
            'plugin_binary_sha256': plugin_hash,
            'qualified_build_archived': True,
            'python': platform.python_version(),
            'os': platform.platform(),
            'cyshaderforge': importlib.metadata.version('cyshaderforge'),
            'cymcpsdk': sdk_version(),
            'configurations': configurations,
        },
    )
    summary = {
        'version': '0.15.0',
        'cpu_tests_passed': cpu,
        'native_mcp_tests_passed': mcp,
        'default_texture_hardware_configurations': 2,
        'default_texture_image_readbacks_verified': 160,
        'custom_texture_image_readbacks_verified': 60,
        'parameter_regression_image_readbacks_verified': 60,
        'total_image_readbacks_verified': images,
        'dataset_observations': observations,
        'embedded_texture_resources_hash_verified': embedded_resources,
        'export_packages_hash_verified': len(packages),
        'installed_engine_modified': False,
        'owned_editor_processes_remaining': owned,
        'arbitrary_materials_qualified': False,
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
            'all_buttons_automated': False,
            'screenshots': {
                name: digest(report / name) for name in ('ui-texture-rejected.png', 'ui-texture-resources.png')
            },
        },
    )
    files = set()
    for pattern in (
        'app/cyshaderforge/*.py',
        'app/cyshaderforge/*.json',
        'app/cyshaderforge/schemas/*.json',
        'app/scripts/*.py',
        'app/tests/test_*.py',
        'app/docs/UNREAL*.md',
        'integrations/unreal/CyShaderForge/Source/**/*.cpp',
        'integrations/unreal/CyShaderForge/Source/**/*.h',
        'integrations/unreal/CyShaderForge/Source/**/*.cs',
        'integrations/unreal/CyShaderForge/Shaders/**/*.usf',
        'integrations/unreal/Host/Source/**/*.cs',
        'integrations/unreal/Host/Source/**/*.cpp',
        'integrations/unreal/Host/Source/**/*.h',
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
            'data/reports/unreal015/VALIDATION.md',
        )
    )
    files.add(plugin)
    write_json(
        report / 'source-manifest.json',
        {'version': '0.15.0', 'sha256': {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}},
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
