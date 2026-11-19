"""Audit retained 0.12 evidence and record the exact source/native environment delivered."""

from pathlib import Path
import argparse
import importlib.metadata
import json
import platform
import shutil
import xml.etree.ElementTree as ET
import psutil
from cyshaderforge import unreal_jobs, unreal
from cyshaderforge.cymcp import sdk_version
from cyshaderforge.project import ROOT, digest, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', type=Path, default=Path('C:/UnrealEngine/UE_5.5'))
    args = parser.parse_args()
    report = ROOT / 'data/reports/unreal012'
    native = ROOT / 'data/test-work/unreal012-mcp-release'
    for source, name in [
        (native / 'test_mcp_targeted_capture_resu0', 'mcp'),
        (native / 'test_mcp_batch_export_cleanup_0', 'mcp-material'),
    ]:
        destination = report / name
        if destination.exists():
            raise ValueError('Preserve existing curated evidence; use a new audit destination')
        destination.mkdir()
        for directory in ('export', 'resumed-export', 'experiment-export', 'dataset'):
            if (source / directory).exists():
                shutil.copytree(source / directory, destination / directory)
        for file in source.glob('finish-*.json'):
            shutil.copyfile(file, destination / file.name)
        for file in source.glob('dataset-result.json'):
            shutil.copyfile(file, destination / file.name)
    verified = 0
    for folder in (
        'targets-compile/export',
        'android-targets/export',
        'mcp/export',
        'mcp/resumed-export',
        'mcp/experiment-export',
        'mcp-material/export',
        'mcp-material/resumed-export',
        'd3d12-offline-host/export',
    ):
        root = report / folder
        hashes = json.loads((root / 'checksums.json').read_text())
        assert all(digest(root / path) == sha for path, sha in hashes.items()), folder
        verified += 1
    for folder, count in [
        ('targets-compile/export', 11),
        ('android-targets/export', 6),
        ('mcp/resumed-export', 2),
        ('mcp-material/resumed-export', 2),
    ]:
        assert unreal_jobs.inspect(report / folder)['counts'] == {'compiled': count}
    host = unreal.report(report / 'd3d12-offline-host/export/experiment')
    validations = [v for node in host['variants'] for v in node['result'].get('host_validations', [])]
    assert any(v['state'] == 'passed' for v in validations) and any(
        v['state'] == 'rejected_outputs' for v in validations
    )
    receipt = next(v['receipt'] for v in validations if v['state'] == 'passed')
    plugin = ROOT / 'integrations/unreal/Host/Binaries/Win64/UnrealEditor-CyShaderForge.dll'
    assert receipt['plugin_sha256'] == digest(plugin)
    dataset = report / 'mcp/dataset'
    manifest = json.loads((dataset / 'manifest.json').read_text())
    files = list(dataset.glob('*.jsonl'))
    assert len(files) == 1 and digest(files[0]) == manifest['sha256']
    assert manifest['outcomes'] == {'compile_only': 1, 'rejected_compile': 1}
    previous = json.loads((ROOT / 'data/reports/unreal011/environment.json').read_text())
    binaries = {
        name: digest(args.engine / 'Engine/Binaries/Win64' / name) for name in previous['engine_binaries_at_delivery']
    }
    assert binaries == previous['engine_binaries_at_delivery']
    binaries['UnrealEditor-VulkanShaderFormat.dll'] = digest(
        args.engine / 'Engine/Binaries/Win64/UnrealEditor-VulkanShaderFormat.dll'
    )
    write_json(
        report / 'environment.json',
        {
            'engine_build': json.loads((args.engine / 'Engine/Build/Build.version').read_text()),
            'engine_binaries_at_delivery': binaries,
            'installed_engine_unchanged_from_011': True,
            'plugin_binary_sha256': digest(plugin),
            'os': platform.platform(),
            'python': platform.python_version(),
            'cymcpsdk': sdk_version(),
            'cyshaderforge': importlib.metadata.version('cyshaderforge'),
            'gpu_workload_hardware': receipt['hardware'],
            'scope': 'Cross-compilation uses NullRHI. Only the retained D3D12 workload executes on the GPU; no GPU timings.',
        },
    )

    def tests(name):
        suites = ET.parse(report / name).getroot().findall('testsuite')
        assert suites and all(int(s.get('errors', '0')) == 0 and int(s.get('failures', '0')) == 0 for s in suites)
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
        'version': '0.12.0',
        'cpu_tests_passed': tests('tests-cpu-release.xml'),
        'native_mcp_tests_passed': tests('tests-mcp-release.xml'),
        'desktop_target_jobs_compiled': 11,
        'android_target_jobs_compiled': 6,
        'negative_capture_controls': 6,
        'export_packages_hash_verified': verified,
        'controlled_host_cases_per_validation': 7,
        'host_correct_variant_passed': True,
        'host_incorrect_variant_rejected': True,
        'new_gpu_timings': False,
        'gain_claim': None,
        'quest_device_tested': False,
        'unreal_vulkan_rhi_replay_qualified': False,
        'model_trained': False,
        'installed_engine_modified': False,
        'owned_editor_processes_remaining': owned,
    }
    write_json(report / 'validation-summary.json', summary)
    write_json(
        report / 'ui-smoke.json',
        {
            'method': 'CyUI --smoke-test; both screenshots visually inspected',
            'interaction_buttons_tested': False,
            'screenshots': {name: digest(report / name) for name in ('ui-batch.png', 'ui-capture.png')},
        },
    )
    files = (
        set(ROOT.glob('app/cyshaderforge/*.py'))
        | set(ROOT.glob('app/cyshaderforge/*.json'))
        | set(ROOT.glob('app/cyshaderforge/schemas/*.json'))
    )
    for pattern in (
        'app/scripts/*.py',
        'app/tests/test_unreal*.py',
        'app/docs/UNREAL*.md',
        'examples/unreal-selection/*.json',
        'integrations/unreal/CyShaderForge/Source/**/*.cpp',
        'integrations/unreal/CyShaderForge/Source/**/*.h',
        'integrations/unreal/CyShaderForge/Source/**/*.cs',
        'integrations/unreal/CyShaderForge/Shaders/**/*.usf',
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
            'integrations/unreal/CyShaderForge/CyShaderForge.uplugin',
            'integrations/unreal/build.ps1',
            'data/reports/unreal012/VALIDATION.md',
        )
    )
    files.update(ROOT.glob('integrations/unreal/Host/Source/**/*.cs'))
    files.update(
        ROOT / p
        for p in (
            'integrations/unreal/Host/ShaderForgeHost.uproject',
            'integrations/unreal/Host/Config/DefaultEngine.ini',
        )
    )
    files.add(plugin)
    write_json(
        report / 'source-manifest.json',
        {'version': '0.12.0', 'sha256': {f.relative_to(ROOT).as_posix(): digest(f) for f in sorted(files)}},
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
