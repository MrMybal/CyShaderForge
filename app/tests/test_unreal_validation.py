"""Independent receipt/readback tests with synthetic host outputs; no GPU timing."""

import json
import shutil
import struct
from pathlib import Path
import pytest
from cyshaderforge import unreal
from cyshaderforge import unreal_validation as host
from cyshaderforge.history import History
from cyshaderforge.memory import TransformationMemory
from cyshaderforge.project import digest, write_json
from test_runtime import Context
from test_unreal import capture, Compiler


class Host(Compiler):
    def run(self, context, p):
        if p.get('action') != 'ValidateGlobal':
            response = super().run(context, p)
            response['compilation'].update(
                engine_version=unreal.load_capture(p['capture'])['engine_version'],
                artifact_encoding='uncompressed_rhi_shader_code_v1',
            )
            write_json(Path(p['destination']) / 'compilation.json', response['compilation'])
            return response
        cap = unreal.load_capture(p['capture'])
        folder = Path(p['destination'])
        folder.mkdir(parents=True)
        code = Path(p['candidate']).read_text(encoding='utf8')
        cases = []
        for count in host.COUNTS:
            values = [((i * 17) ^ 0x5A5A) if i < count else 0xCDCDCDCD for i in range(count + 64)]
            wrong = (code == 'wrong output' and count == 65) or (code == 'wrong guard' and count == 0)
            if wrong:
                values[0] ^= 1
            file = folder / f'count-{count}.bin'
            file.write_bytes(struct.pack('<' + 'I' * len(values), *values))
            cases.append(
                {
                    'id': f'count-{count}',
                    'count': count,
                    'groups_x': max(1, (count + 63) // 64),
                    'guard_elements': 64,
                    'passed': not wrong,
                    'failed_elements': int(wrong),
                    'output': file.name,
                    'sha256': digest(file),
                }
            )
        result = {
            'schemaVersion': 1,
            'workload_id': 'controlled_global_v1',
            'context_id': cap['context_id'],
            'candidate_sha256': digest(Path(p['candidate'])),
            'artifact_sha256': digest(Path(p['artifact'])),
            'engine_version': cap['engine_version'],
            'hardware': {'name': 'Synthetic GPU', 'vendor_id': 1, 'device_id': 2, 'driver_version': 'test'},
            'plugin_sha256': 'a' * 64,
            'backend': 'Vulkan' if p['backend'] == 'vulkan' else 'D3D12',
            'conditions': 'Synthetic host data; no real execution',
            'outputs_validated': all(c['passed'] for c in cases),
            'benchmarked': False,
            'cases': cases,
            'scope': 'Synthetic contract test',
        }
        write_json(folder / 'validation.json', result)
        return {'ok': True, 'result': result, 'directory': str(folder), 'log': str(folder / 'engine.log')}


def experiment(tmp_path, code='equivalent', shader_format='PCD3D_SM6'):
    cap = capture(tmp_path, 'global', 'compute')
    data = unreal.load_capture(cap)
    data['selection'].update(shader_type='FCysfSmokeCS', entry='MainCS', shader_format=shader_format)
    write_json(cap / 'capture.json', data)
    context = Context(tmp_path / 'job')
    root = unreal.create(context, cap)['experiment']
    result = unreal.propose(context, root, code, Host(), 'engine', 'host')
    return context, Path(root), result['variant']


@pytest.mark.parametrize('code,passed', [('equivalent', True), ('wrong output', False), ('wrong guard', False)])
def test_host_outputs_and_guards_are_separate_from_compilation(tmp_path, code, passed):
    context, root, vid = experiment(tmp_path, code)
    assert host.workloads(root)['workloads'][0]['applicable']
    result = host.validate(context, root, vid, Host(), 'engine', 'host')
    assert result['passed'] == passed and result['validation']['receipt']['benchmarked'] is False
    assert len(result['validation']['receipt']['cases']) == 7
    assert result['report']['variants'][-1]['status'] == 'compiled'
    assert result['validation']['state'] == ('passed' if passed else 'rejected_outputs')
    feedback = unreal.prepare(root, vid)['prompt']['host_validation_feedback'][-1]
    assert feedback['state'] == result['validation']['state']
    assert bool(feedback['failed_cases']) == (not passed)


def test_validation_memory_labels_and_portable_evidence(tmp_path):
    context, root, vid = experiment(tmp_path)
    memory = TransformationMemory(tmp_path / 'memory')
    first = memory.record(root, vid)
    assert first['outcome'] == 'compile_only'
    result = host.validate(context, root, vid, Host(), 'engine', 'host')
    second = memory.record(root, vid)
    assert second['recorded'] and second['evidence_id'] != first['evidence_id']
    assert second['outcome'] == 'validated_only' and second['pattern']['statistics']['wins'] == 0
    assert not memory.record(root, vid)['recorded']
    unreal.export(root, tmp_path / 'export')
    shutil.rmtree(root)
    saved = unreal.report(tmp_path / 'export/experiment')
    record = saved['variants'][-1]['result']['host_validations'][-1]
    assert Path(record['directory']).is_relative_to(tmp_path / 'export')
    file = Path(record['directory']) / record['receipt']['cases'][0]['output']
    file.write_bytes(b'changed')
    with pytest.raises(ValueError, match='evidence changed'):
        unreal.report(tmp_path / 'export/experiment')


def test_no_adapter_or_wrong_backend_rejects_before_execution(tmp_path):
    cap = capture(tmp_path)
    context = Context(tmp_path / 'job')
    root = unreal.create(context, cap)['experiment']
    assert not host.workloads(root)['workloads'][0]['applicable']
    with pytest.raises(ValueError, match='No host workload'):
        host.validate(context, root, None, Host(), 'engine', 'host')
    other = tmp_path / 'other'
    other.mkdir()
    context, root, vid = experiment(other)
    with pytest.raises(ValueError, match='backend differs'):
        host.validate(context, root, vid, Host(), 'engine', 'host', backend='vulkan')


def test_incomplete_or_false_receipt_is_rejected_and_error_is_retained(tmp_path):
    class FalseHost(Host):
        def run(self, context, p):
            response = super().run(context, p)
            if p.get('action') == 'ValidateGlobal':
                response['result']['cases'][0]['passed'] = False
                write_json(Path(p['destination']) / 'validation.json', response['result'])
            return response

    context, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError, match='independent readback'):
        host.validate(context, root, vid, FalseHost(), 'engine', 'host')
    report = unreal.report(root)
    assert report['variants'][0]['result']['host_validations'][-1]['state'] == 'error'


def test_host_validation_failure_has_a_negative_memory_label(tmp_path):
    context, root, vid = experiment(tmp_path, 'wrong output')
    host.validate(context, root, vid, Host(), 'engine', 'host')
    row = TransformationMemory(tmp_path / 'memory').record(root, vid)
    assert row['outcome'] == 'rejected_host_validation'
    assert row['pattern']['statistics']['wins'] == 0 and row['pattern']['statistics']['failures'] == 1


def test_legacy_encoding_is_refused_before_starting_unreal(tmp_path):
    context, root, vid = experiment(tmp_path)
    with History(root) as h:
        node = h.get(vid)
        node['result']['compilation'].pop('artifact_encoding')
        h.finish(vid, node['status'], node['reason'], node['result'])
    with pytest.raises(ValueError, match='legacy artifacts'):
        host.validate(context, root, vid, Host(), 'engine', 'host')


def test_new_unmeasured_unreal_capture_can_retrieve_historical_host_validation(tmp_path):
    first = tmp_path / 'first'
    first.mkdir()
    context, root, vid = experiment(first)
    host.validate(context, root, vid, Host(), 'engine', 'host')
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid)
    second = tmp_path / 'second'
    second.mkdir()
    _, other, _ = experiment(second)
    hints = memory.hints(other, 'manual')
    assert hints['matches'][0]['context_match'] == 'historical_unreal_host_context'
    assert hints['matches'][0]['statistics']['wins'] == 0


def test_vulkan_feature_level_follows_the_captured_format(tmp_path):
    class TrackingHost(Host):
        levels = []

        def run(self, context, p):
            if p.get('action') == 'ValidateGlobal':
                self.levels.append(p['feature_level'])
            return super().run(context, p)

    context, root, vid = experiment(tmp_path, shader_format='SF_VULKAN_SM5')
    worker = TrackingHost()
    assert host.validate(context, root, vid, worker, 'engine', 'host', backend='vulkan')['passed']
    assert worker.levels == ['sm5', 'sm5']


def test_wrong_rhi_in_a_receipt_is_not_accepted(tmp_path):
    class WrongRHI(Host):
        def run(self, context, p):
            response = super().run(context, p)
            if p.get('action') == 'ValidateGlobal':
                response['result']['backend'] = 'D3D12'
            return response

    context, root, vid = experiment(tmp_path, shader_format='SF_VULKAN_SM5')
    with pytest.raises(ValueError, match='backend differs'):
        host.validate(context, root, vid, WrongRHI(), 'engine', 'host', backend='vulkan')


def test_worker_captures_vulkan_offline_but_replays_on_the_explicit_rhi(tmp_path, monkeypatch):
    import re
    from types import SimpleNamespace
    from cyshaderforge import unreal_worker

    engine = tmp_path / 'engine'
    exe = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'')
    write_json(engine / 'Engine/Build/Build.version', {})
    project = tmp_path / 'Host.uproject'
    project.write_text('{}', encoding='utf8')
    destination = tmp_path / 'capture'
    launches = []

    def run(command, **kwargs):
        launches.append(command)
        target = destination if len(launches) == 1 else tmp_path / 'replay'
        target.mkdir()
        write_json(target / ('capture.json' if len(launches) == 1 else 'validation.json'), {})
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(unreal_worker.subprocess, 'run', run)
    request = {
        'engine': str(engine),
        'host_project': str(project),
        'destination': str(destination),
        'action': 'ExportGlobal',
        'backend': 'vulkan',
        'feature_level': 'sm5',
    }
    assert unreal_worker.execute(request)['ok']
    flags = lambda command: set(re.findall(r'(?<!\S)(-[A-Za-z0-9]+)(?=\s|$)', command))
    assert (
        '-nullrhi' in flags(launches[0])
        and '-Format="SF_VULKAN_SM5"' in launches[0]
        and '-vulkan' not in flags(launches[0])
    )
    replay = {**request, 'action': 'ValidateGlobal', 'destination': str(tmp_path / 'replay')}
    assert unreal_worker.execute(replay)['ok']
    assert {'-vulkan', '-sm5'} <= flags(launches[1]) and '-nullrhi' not in flags(launches[1])
    request.update(destination=str(tmp_path / 'second'), backend='d3d12')
    with pytest.raises(ValueError, match='SM6 for D3D12'):
        unreal_worker.execute(request)


def test_exported_receipt_warning_paths_do_not_prevent_validation_after_move(tmp_path):
    class WarningHost(Host):
        def run(self, context, p):
            response = super().run(context, p)
            if p.get('action') != 'ValidateGlobal':
                response['compilation']['diagnostics'] = [str(Path(p['candidate']).resolve()) + ': synthetic warning']
                write_json(Path(p['destination']) / 'compilation.json', response['compilation'])
            return response

    source = tmp_path / 'source'
    source.mkdir()
    cap = capture(source, 'global', 'compute')
    data = unreal.load_capture(cap)
    data['selection'].update(shader_type='FCysfSmokeCS', entry='MainCS')
    write_json(cap / 'capture.json', data)
    context = Context(tmp_path / 'job')
    root = unreal.create(context, cap)['experiment']
    node = unreal.propose(context, root, 'equivalent', WarningHost(), 'engine', 'host')['variant']
    unreal.export(root, tmp_path / 'export')
    shutil.rmtree(root)
    assert host.validate(context, tmp_path / 'export/experiment', node, WarningHost(), 'engine', 'host')['passed']


def test_worker_explicit_mobile_format_overrides_backend_level_defaults(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from cyshaderforge import unreal_worker

    engine = tmp_path / 'engine'
    exe = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'')
    write_json(engine / 'Engine/Build/Build.version', {})
    project = tmp_path / 'Host.uproject'
    project.write_text('{}', encoding='utf8')
    destination = tmp_path / 'mobile'

    def run(command, **kwargs):
        assert '-Format="SF_VULKAN_ES31_ANDROID"' in command and '-nullrhi' in command
        assert '-AllowCommandletRendering' not in command and '-graphicsadapter' not in command
        destination.mkdir()
        write_json(destination / 'capture.json', {})
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(unreal_worker.subprocess, 'run', run)
    assert unreal_worker.execute(
        {
            'engine': str(engine),
            'host_project': str(project),
            'destination': str(destination),
            'action': 'ExportGlobal',
            'backend': 'd3d12',
            'feature_level': 'sm5',
            'shader_format': 'SF_VULKAN_ES31_ANDROID',
        }
    )['ok']
