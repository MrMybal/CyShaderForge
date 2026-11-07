"""Bounded Unreal timeout diagnostics; preserve CyToolsCore cancellation and process ownership."""

from pathlib import Path
import hashlib
import re
from cytools_core import CyToolError
from cytools_core.workers import ProcessWorker


def timeout_diagnostic(parameters):
    destination = Path(parameters['destination']).resolve()
    log = destination.parent / (destination.name + '.engine.log')
    result = {
        'schemaVersion': 1,
        'kind': 'CyShaderForge.UnrealWorkerTimeout',
        'action': parameters.get('action', 'Compile'),
        'backend': parameters.get('backend'),
        'feature_level': parameters.get('feature_level'),
        'engine_log': str(log),
        'log_available': False,
        'phase_hint': 'unknown',
        'slow_shader_compiles': [],
        'benchmarked': False,
        'shader_execution_verified': False,
        'scope': 'Sampled compiler log diagnostics; not GPU timings or proof that the requested shader executed',
    }
    output = {
        'CaptureScene': 'material-capture.json',
        'RenderScene': 'scene-readbacks.json',
        'Compile': 'compilation.json',
    }.get(result['action'])
    result['action_output_present'] = (destination / output).is_file() if output else None
    try:
        with log.open('rb') as stream:
            size = stream.seek(0, 2)
            stream.seek(0)
            head = stream.read(32768)
            stream.seek(max(len(head), size - 32768))
            tail = stream.read(32768)
    except OSError:
        return result
    sample = head + b'\n' + tail
    text = sample.decode('utf8', errors='replace')
    result.update(
        log_available=True,
        log_bytes=size,
        sampled_bytes=len(head) + len(tail),
        log_sample_sha256=hashlib.sha256(sample).hexdigest(),
        sample_complete=size <= 65536,
    )
    marker = 'Executing Class /Script/CyShaderForge.CyShaderForgeCommandlet' in text or 'Cmd: MAP LOAD FILE=' in text
    result['commandlet_marker_seen'] = marker
    pattern = r'LogShaderCompilers: Display: Job ([A-Za-z0-9_]{1,256})\(permutation (\d{1,10}), format ([A-Z0-9_]{1,64})\) compile time exceeded threshold \((\d{1,12}(?:\.\d{1,6})?)s\)'
    rows = [
        {'shader_type': t, 'permutation': int(p), 'shader_format': f, 'compile_seconds': float(s)}
        for t, p, f, s in re.findall(pattern, text)
    ]
    result['slow_shader_compiles'] = rows[-32:]
    materials = re.findall(
        r'LogMaterial: Display: Missing cached shadermap for ([A-Za-z0-9_-]{1,256}) in ([A-Z0-9_]{1,64}),', text
    )
    result['material_shader_compiles'] = [
        {'material': name, 'shader_format': format} for name, format in materials[-32:]
    ]
    result['phase_hint'] = (
        'commandlet_initialization_or_execution_observed'
        if marker
        else 'material_shader_compilation_observed'
        if materials
        else 'shader_compilation_observed'
        if rows
        else 'unknown'
    )
    return result


class UnrealNativeWorker(ProcessWorker):
    def run(self, context, parameters):
        try:
            return super().run(context, parameters)
        except CyToolError as error:
            if error.code != 'Timeout' or 'destination' not in parameters:
                raise
            if parameters.get('action') in ('Cook', 'RuntimeProbe', 'AndroidPackage'):
                raise
            try:
                diagnostic = timeout_diagnostic(parameters)
            except (OSError, ValueError, TypeError):
                raise error
            # Never copy arbitrary log lines: project logs can contain configuration credentials.
            context.log('Unreal response timeout; native log: ' + diagnostic['engine_log'])
            raise CyToolError(
                error.code,
                error.message + '; Unreal ' + diagnostic['action'] + '; log: ' + diagnostic['engine_log'],
                details={'native_diagnostic': diagnostic, 'worker_details': error.details},
                recoverable=error.recoverable,
                suggested_action=error.suggested_action,
            ) from error
