import json
from pathlib import Path
import sys
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.process_worker import ProcessWorker
from cyshaderforge.unreal_native_worker import UnrealNativeWorker, timeout_diagnostic
from test_runtime import Context


def request(tmp_path):
    return {
        'action': 'CaptureScene',
        'destination': str(tmp_path / 'capture'),
        'backend': 'vulkan',
        'feature_level': 'sm5',
    }


def test_timeout_retains_code_and_only_whitelisted_log_fields(tmp_path, monkeypatch):
    (tmp_path / 'capture.engine.log').write_text(
        'SecurityToken=private-fixture-value\nLogShaderCompilers: Display: Job FTSRRejectShadingCS(permutation 43, format SF_VULKAN_SM5) compile time exceeded threshold (123.75s)\n'
    )

    def fail(*args):
        raise CyToolError('Timeout', 'deadline', details={'owned_child_stopped': True})

    monkeypatch.setattr(ProcessWorker, 'run', fail)
    with pytest.raises(CyToolError) as caught:
        UnrealNativeWorker([sys.executable]).run(Context(tmp_path / 'job'), request(tmp_path))
    error = caught.value
    diagnostic = error.details['native_diagnostic']
    assert error.code == 'Timeout' and error.details['worker_details'] == {'owned_child_stopped': True}
    assert diagnostic['phase_hint'] == 'shader_compilation_observed'
    assert diagnostic['slow_shader_compiles'] == [
        {
            'shader_type': 'FTSRRejectShadingCS',
            'permutation': 43,
            'shader_format': 'SF_VULKAN_SM5',
            'compile_seconds': 123.75,
        }
    ]
    assert 'private-fixture-value' not in json.dumps(error.to_dict())


def test_sampling_is_bounded_and_does_not_infer_absent_markers(tmp_path):
    log = tmp_path / 'capture.engine.log'
    log.write_bytes(b'x' * 100000 + b'\nExecuting Class /Script/CyShaderForge.CyShaderForgeCommandlet\n')
    result = timeout_diagnostic(request(tmp_path))
    assert result['sampled_bytes'] <= 65536 and not result['sample_complete']
    assert result['phase_hint'] == 'commandlet_initialization_or_execution_observed'
    log.unlink()
    assert not timeout_diagnostic(request(tmp_path))['log_available']


def test_material_cache_progress_does_not_claim_shader_execution(tmp_path):
    (tmp_path / 'capture.engine.log').write_text(
        'LogMaterial: Display: Missing cached shadermap for WorldGridMaterial in VULKAN_SM5, Default, SM5, Editor\n'
    )
    result = timeout_diagnostic(request(tmp_path))
    assert result['phase_hint'] == 'material_shader_compilation_observed'
    assert result['material_shader_compiles'] == [{'material': 'WorldGridMaterial', 'shader_format': 'VULKAN_SM5'}]
    assert not result['action_output_present'] and not result['commandlet_marker_seen']


def test_cancellation_is_not_reclassified(tmp_path, monkeypatch):
    error = CyToolError('Cancelled', 'stop')

    def fail(*args):
        raise error

    monkeypatch.setattr(ProcessWorker, 'run', fail)
    with pytest.raises(CyToolError) as caught:
        UnrealNativeWorker([sys.executable]).run(Context(tmp_path / 'job'), request(tmp_path))
    assert caught.value is error


def test_real_owned_child_timeout_still_stops_process(tmp_path):
    worker = UnrealNativeWorker([sys.executable, '-c', 'import time;time.sleep(60)'], idle_timeout=0.15)
    with pytest.raises(CyToolError) as caught:
        worker.run(Context(tmp_path), request(tmp_path))
    assert caught.value.code == 'Timeout' and worker.process is None
    assert caught.value.details['native_diagnostic']['action'] == 'CaptureScene'
