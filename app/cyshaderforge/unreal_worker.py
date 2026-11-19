"""CyShaderForge one-shot worker; executes only the CyShaderForge Unreal commandlet."""

from pathlib import Path
import json
import subprocess
import sys
import traceback


def unreal_command(executable, arguments, host=None):
    # Unreal parses the raw Windows command line: -Key="value with spaces", rather than "-Key=value with spaces".
    encoded = []
    for argument in arguments:
        if '=' in argument:
            key, value = argument.split('=', 1)
            if any(c in value for c in ('"', '\r', '\n', '\0')):
                raise ValueError('Unreal option contains unsupported quoting/control characters')
            encoded.append(key + '="' + value + '"')
        else:
            encoded.append(argument)
    return subprocess.list2cmdline([str(executable)] + ([str(host)] if host else [])) + ' ' + ' '.join(encoded)


def engine_command(executable, host, arguments):
    return unreal_command(executable, arguments, host)


def execute(request):
    if request.get('action') == 'AndroidPackage':
        from cyshaderforge.unreal_android_package import execute as package

        return package(request)
    if request.get('action') == 'RuntimeProbe':
        from cyshaderforge.unreal_runtime import execute as runtime

        return runtime(request)
    if request.get('action') == 'Cook':
        from cyshaderforge.unreal_cook import execute as cook

        return cook(request)
    engine = Path(request['engine']).resolve()
    host = Path(request['host_project']).resolve()
    executable = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    if not executable.is_file() or not (engine / 'Engine/Build/Build.version').is_file():
        raise ValueError('Unreal editor installation not found')
    if host.suffix != '.uproject' or not host.is_file():
        raise ValueError('A compiled Unreal host project with CyShaderForge enabled is required')
    destination = Path(request['destination']).resolve()
    if destination.exists():
        raise ValueError('Choose a new compilation destination')
    destination.parent.mkdir(parents=True, exist_ok=True)
    log = destination.parent / (destination.name + '.engine.log')
    if log.exists():
        raise ValueError('Choose a new compilation log destination')
    action = request.get('action', 'Compile')
    if action not in (
        'Compile',
        'Catalog',
        'ExportGlobal',
        'CaptureMaterial',
        'InspectAssets',
        'CaptureMaterialTarget',
        'CompileBatch',
        'ImportDebug',
        'Smoke',
        'MaterialSmoke',
        'MaterialFixture',
        'MaterialParametersFixture',
        'MaterialTextureFixture',
        'MaterialMipFixture',
        'MaterialTrilinearFixture',
        'MaterialArrayFixture',
        'ValidateGlobal',
        'ValidateRaster',
        'SceneFixture',
        'LitSceneFixture',
        'PostProcessSceneFixture',
        'PostProcessUVSceneFixture',
        'CaptureScene',
        'RenderScene',
    ):
        raise ValueError('Unknown CyShaderForge Unreal action')
    if action == 'ExportGlobal':
        request = dict(request)
        # Compilation targets belong to the engine compiler, independently of the installed GPU.
        backend = request.get('backend', 'd3d12')
        level = request.get('feature_level', 'sm6')
        if not request.get('shader_format') and (
            backend not in ('d3d12', 'vulkan') or level not in ('sm5', 'sm6') or (backend == 'd3d12' and level != 'sm6')
        ):
            raise ValueError('Choose SM6 for D3D12 or SM5/SM6 for Vulkan')
        request['shader_format'] = request.get('shader_format') or (
            'PCD3D_SM6' if backend == 'd3d12' else 'SF_VULKAN_' + level.upper()
        )
    arguments = [
        '-run=CyShaderForge',
        f'-Action={action}',
        f'-Destination={destination}',
        '-unattended',
        '-nop4',
        '-nosplash',
        '-nocrashreports',
        f'-abslog={log}',
    ]
    if action in (
        'Compile',
        'Catalog',
        'ExportGlobal',
        'CaptureMaterial',
        'ImportDebug',
        'InspectAssets',
        'CaptureMaterialTarget',
        'CompileBatch',
    ):
        arguments.append('-nowrite')
    if action in ('InspectAssets', 'CaptureMaterialTarget'):
        from cyshaderforge.unreal_asset_audit import load_plan

        plan = load_plan(request['source'], action)
        if action == 'InspectAssets':
            arguments.append('-NoShaderCompile')
        if action == 'CaptureMaterialTarget':
            arguments += [
                f'-CysfCaptureDir={destination / "captures"}',
                f'-CysfAuditDir={destination / "audit"}',
                '-CysfFreshShaderKey',
                f'-CysfShaderFilter={plan.get("shader_filter", "MobileBasePass")}',
                f'-CysfShaderFormat={plan["shader_format"]}',
            ]
    for field, option in {
        'capture': 'Capture',
        'candidate': 'Candidate',
        'shader_type': 'Type',
        'permutation': 'Permutation',
        'material': 'Material',
        'source': 'Source',
        'shader_format': 'Format',
        'stage': 'Stage',
        'entry': 'Entry',
        'family': 'Family',
        'vertex_factory': 'VertexFactory',
        'shader_pipeline': 'Pipeline',
        'artifact': 'Artifact',
        'compilation': 'Compilation',
    }.items():
        if field in request:
            arguments.append(f'-{option}={request[field]}')
    if action in (
        'CaptureMaterial',
        'Smoke',
        'MaterialSmoke',
        'MaterialFixture',
        'MaterialParametersFixture',
        'MaterialTextureFixture',
        'MaterialMipFixture',
        'MaterialTrilinearFixture',
        'MaterialArrayFixture',
        'ValidateGlobal',
        'ValidateRaster',
        'SceneFixture',
        'LitSceneFixture',
        'PostProcessSceneFixture',
        'PostProcessUVSceneFixture',
        'CaptureScene',
        'RenderScene',
    ):
        backend = request.get('backend', 'd3d12')
        if backend not in ('d3d12', 'vulkan'):
            raise ValueError('Choose d3d12 or vulkan')
        level = request.get('feature_level', 'sm6')
        if level not in ('sm5', 'sm6') or (backend == 'd3d12' and level != 'sm6'):
            raise ValueError('Choose SM6 for D3D12 or SM5/SM6 for Vulkan')
        arguments += [
            '-AllowCommandletRendering',
            '-' + backend,
            '-' + level,
            f"-graphicsadapter={int(request.get('adapter', 0))}",
        ]
        # Opt-in; the caller has already checked D3D12 and Windows developer mode.
        if action == 'RenderScene' and request.get('stable_power_state') is True:
            arguments.append('-dpcvars=D3D12.StablePowerState=2')
    else:
        arguments.append('-nullrhi')
    # Unreal helper services may outlive the editor. They must never inherit a task log handle.
    result = subprocess.run(
        engine_command(executable, host, arguments),
        executable=str(executable),
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        cwd=host.parent,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    report = (
        destination
        / {
            'Compile': 'compilation.json',
            'Catalog': 'catalog.json',
            'ExportGlobal': 'capture.json',
            'InspectAssets': 'asset-audit.json',
            'CaptureMaterialTarget': 'material-target-capture.json',
            'CompileBatch': 'compile-batch.json',
            'ImportDebug': 'capture.json',
            'CaptureMaterial': 'material-capture.json',
            'Smoke': 'smoke.json',
            'MaterialSmoke': 'material-capture.json',
            'MaterialFixture': 'material-capture.json',
            'MaterialParametersFixture': 'material-capture.json',
            'MaterialTextureFixture': 'material-capture.json',
            'MaterialMipFixture': 'material-capture.json',
            'MaterialTrilinearFixture': 'material-capture.json',
            'MaterialArrayFixture': 'material-capture.json',
            'ValidateGlobal': 'validation.json',
            'ValidateRaster': 'validation.json',
            'SceneFixture': 'material-capture.json',
            'LitSceneFixture': 'material-capture.json',
            'PostProcessSceneFixture': 'material-capture.json',
            'PostProcessUVSceneFixture': 'material-capture.json',
            'CaptureScene': 'material-capture.json',
            'RenderScene': 'scene-readbacks.json',
        }[action]
    )
    if result.returncode or not report.is_file():
        tail = (
            log.read_text(encoding='utf8', errors='replace')[-5000:] if log.is_file() else 'No engine log was produced'
        )
        raise ValueError(f'Unreal commandlet failed ({result.returncode}); {log}\n{tail}')
    if action == 'CaptureMaterialTarget':
        from cyshaderforge.unreal_asset_audit import capture_index

        capture_index(destination)
    return {
        'ok': True,
        'compilation' if action == 'Compile' else 'result': json.loads(report.read_text(encoding='utf-8-sig')),
        'directory': str(destination),
        'log': str(log),
    }


if __name__ == '__main__':
    sys.stdin.reconfigure(encoding='utf8')
    sys.stdout.reconfigure(encoding='utf8')
    try:
        response = execute(json.load(sys.stdin)['parameters'])
    except Exception as error:
        response = {'ok': False, 'error': str(error)}
    print(json.dumps(response, ensure_ascii=False, allow_nan=False), flush=True)
