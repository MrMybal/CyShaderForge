"""Cook audit decisions and input bounds. Synthetic files; no native cook claim."""

import json
import re
from pathlib import Path

import pytest
from cyshaderforge.project import write_json
from cyshaderforge.unreal_cook import _CookProcess, read_audit, summarize, validate_request


@pytest.mark.parametrize(
    'maps',
    [
        [],
        ['/Game/Map', '/Game/Map'],
        ['../Map'],
        ['/Game/Map?exec=x'],
        ['/Game//Map'],
        ['/Game/Map+Other'],
        ['/Game/Map\n'],
        ['/Game/A'] * 33,
    ],
)
def test_cook_map_names_are_bounded_packages(maps):
    with pytest.raises(ValueError):
        validate_request({'maps': maps})


@pytest.mark.parametrize(
    'field,value',
    [
        ('capture_filter', 'a\n'),
        ('capture_filter', 'a' * 257),
        ('required_contexts', ['invalid']),
        ('required_contexts', ['a' * 64] * 2),
        ('timeout_seconds', 0),
        ('timeout_seconds', False),
        ('timeout_seconds', 1.5),
        ('timeout_seconds', 86401),
    ],
)
def test_cook_filter_and_contexts_are_bounded(field, value):
    with pytest.raises(ValueError):
        validate_request({'maps': ['/Game/Map'], field: value})


def audit(root):
    write_json(
        root / 'audit/session.json', {'engine_version': '5.5.4-0+UE5', 'cook': True, 'engine_hooks_compiled': True}
    )
    file = root / 'cooked/Windows/Project/Content/Map.umap'
    file.parent.mkdir(parents=True)
    file.write_bytes(b'synthetic cooked map')
    return {
        'engine_version': '5.5.4-0+UE5',
        'cook': True,
        'context_id': 'a' * 64,
        'candidate_sha256': 'b' * 64,
        'original_sha256': 'c' * 64,
        'state': 'host_validated',
    }


def test_cook_completion_does_not_imply_required_shader_was_exercised(tmp_path):
    audit(tmp_path)
    result = summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], ['a' * 64])
    assert result['cook_completed'] and not result['required_contexts_exercised']
    assert result['missing_contexts'] == ['a' * 64] and not result['runtime_validated'] and result['gain_claim'] is None
    assert result['cooked_files'][0]['sha256']


def test_cook_requires_actual_matching_hook_audit(tmp_path):
    row = audit(tmp_path)
    write_json(tmp_path / 'audit/applied-job.json', row)
    result = summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], ['a' * 64])
    assert result['required_contexts_exercised'] and len(result['applied_overrides']) == 1
    row['state'] = 'validation_only'  # overrides without scene evidence may be cooked
    write_json(tmp_path / 'audit/applied-job.json', row)
    assert len(summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])['applied_overrides']) == 1
    row['state'] = 'unknown'
    write_json(tmp_path / 'audit/applied-job.json', row)
    with pytest.raises(ValueError, match='Invalid cook substitution'):
        summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])
    with pytest.raises(ValueError, match='exact engine'):
        summarize(tmp_path, '5.5.4-999+UE5', ['/Game/Map'], [])


def test_cook_refuses_empty_output_even_if_engine_exits_successfully(tmp_path):
    write_json(
        tmp_path / 'audit/session.json', {'engine_version': '5.5.4-0+UE5', 'cook': True, 'engine_hooks_compiled': True}
    )
    with pytest.raises(ValueError, match='no project output'):
        summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])


def test_native_cook_command_routes_outputs_to_the_requested_isolated_directory(tmp_path, monkeypatch):
    from cyshaderforge.unreal_cook import execute

    engine = tmp_path / 'engine'
    host = tmp_path / 'project/Game.uproject'
    host.parent.mkdir()
    host.write_text('{}')
    exe = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'synthetic executable')
    write_json(engine / 'Engine/Build/Build.version', {'MajorVersion': 5, 'MinorVersion': 5, 'PatchVersion': 4})
    destination = tmp_path / 'proof'

    def native_cook(self, command, timeout):
        assert timeout == 1800
        # The official CookCommandlet consumes OutputDir, while AutomationTool
        # exposes CookOutputDir. Catch routing regressions between those layers.
        match = re.search(r'-OutputDir="([^"]+)"', command)
        assert match, 'CookCommandlet must receive its actual output override option'
        output = Path(match[1])
        assert output.is_relative_to(destination) and output.name == 'Windows'
        file = output / 'Game/Content/Map.umap'
        file.parent.mkdir(parents=True)
        file.write_bytes(b'synthetic cooked map')
        write_json(
            destination / 'audit/session.json',
            {'engine_version': '5.5.4-0+UE5', 'cook': True, 'engine_hooks_compiled': True},
        )
        return 0

    monkeypatch.setattr(_CookProcess, 'execute', native_cook)
    result = execute(
        {'engine': str(engine), 'host_project': str(host), 'destination': str(destination), 'maps': ['/Game/Map']}
    )
    assert result['result']['cook_completed'] and result['result']['cooked_files'][0]['file'].startswith(
        'cooked/Windows/'
    )
    assert not (host.parent / 'Saved/Cooked').exists()


def test_cook_reports_rejected_and_unapplied_overrides(tmp_path):
    audit(tmp_path)
    assert summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])['unapplied_overrides'] is None  # older plugin: unknown
    write_json(
        tmp_path / 'audit/session.json',
        {
            'engine_version': '5.5.4-0+UE5',
            'cook': True,
            'engine_hooks_compiled': True,
            'loaded_overrides': ['a' * 64],
            'rejected_overrides': [{'context_id': 'd' * 64, 'reason': 'compiler build changed'}],
        },
    )
    write_json(
        tmp_path / 'audit/overrides-status.json',
        {'schemaVersion': 1, 'applied': [], 'unapplied': ['a' * 64], 'rejected': 1},
    )
    result = summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])
    assert (
        result['unapplied_overrides'] == ['a' * 64]
        and result['rejected_overrides'][0]['reason'] == 'compiler build changed'
    )


def test_rules_and_material_replacement_counts_are_retained(tmp_path):
    audit(tmp_path)
    rules = {'schemaVersion': 1, 'SF_VULKAN_ES31_ANDROID/material-code': {'applied': 3, 'skipped': {'no match': 7}}}
    write_json(tmp_path / 'audit/rules-status.json', rules)
    result = summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])
    assert result['rules_status'] == rules and result['rules_applied_total'] == 3
    assert result['rules_status_complete'] and not result['runtime_validated']


@pytest.mark.parametrize('applied,skipped', [(-1, {}), (True, {}), (1, {'reason': -1}), (1, {'reason': '2'})])
def test_malformed_rule_counts_cannot_be_reported_as_audited(tmp_path, applied, skipped):
    audit(tmp_path)
    write_json(
        tmp_path / 'audit/rules-status.json',
        {'schemaVersion': 1, 'format/rule': {'applied': applied, 'skipped': skipped}},
    )
    with pytest.raises(ValueError, match='rules-status'):
        summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])


def test_missing_rules_are_unknown_and_strict_package_audit_refuses_them(tmp_path):
    audit(tmp_path)
    session = {
        'engine_version': '5.5.4-0+UE5',
        'cook': True,
        'engine_hooks_compiled': True,
        'platform_rules': {'SF_VULKAN_ES31_ANDROID': ['strip-directional-light']},
    }
    write_json(tmp_path / 'audit/session.json', session)
    write_json(
        tmp_path / 'audit/overrides-status.json', {'schemaVersion': 1, 'applied': [], 'unapplied': [], 'rejected': 0}
    )
    result = summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])
    assert result['rules_status'] is None and result['rules_applied_total'] is None
    assert result['rules_status_complete'] is False
    with pytest.raises(ValueError, match='missing rules-status'):
        read_audit(tmp_path / 'audit', require_status=True)


def test_older_audit_configuration_is_unknown_until_rebuilt(tmp_path):
    audit(tmp_path)
    write_json(
        tmp_path / 'audit/overrides-status.json', {'schemaVersion': 1, 'applied': [], 'unapplied': [], 'rejected': 0}
    )
    assert read_audit(tmp_path / 'audit')['rules_status_complete'] is False
    with pytest.raises(ValueError, match='rebuild the Editor plugin'):
        read_audit(tmp_path / 'audit', require_status=True)
    write_json(
        tmp_path / 'audit/session.json',
        {
            'engine_version': '5.5.4-0+UE5',
            'cook': True,
            'engine_hooks_compiled': True,
            'platform_rules': {},
            'material_code': {},
        },
    )
    result = read_audit(tmp_path / 'audit', require_status=True)
    assert result['rules_status_complete'] is True and result['rules_applied_total'] is None


def test_disabled_preprocessing_cannot_be_mistaken_for_an_audited_cook(tmp_path):
    audit(tmp_path)
    write_json(
        tmp_path / 'audit/session.json',
        {
            'engine_version': '5.5.4-0+UE5',
            'cook': True,
            'engine_hooks_compiled': True,
            'preprocess_available': False,
            'preprocess_error': 'JobCache=0',
        },
    )
    with pytest.raises(ValueError, match='preprocessing hook was unavailable.*JobCache=0'):
        summarize(tmp_path, '5.5.4-0+UE5', ['/Game/Map'], [])


def test_timeout_keeps_a_failure_receipt_and_never_summarizes_an_incomplete_cook(tmp_path, monkeypatch):
    import subprocess

    from cyshaderforge.unreal_cook import execute

    engine = tmp_path / 'engine'
    executable = engine / 'Engine/Binaries/Win64/UnrealEditor-Cmd.exe'
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b'fake')
    write_json(engine / 'Engine/Build/Build.version', {'MajorVersion': 5, 'MinorVersion': 5, 'PatchVersion': 4})
    host = tmp_path / 'host/Game.uproject'
    host.parent.mkdir()
    host.write_text('{}')
    output = tmp_path / 'cook'

    def timeout(self, command, seconds):
        assert seconds == 7
        raise subprocess.TimeoutExpired(command, seconds)

    monkeypatch.setattr(_CookProcess, 'execute', timeout)
    with pytest.raises(ValueError, match='timed out after 7 seconds'):
        execute(
            {
                'engine': str(engine),
                'host_project': str(host),
                'destination': str(output),
                'maps': ['/Game/Map'],
                'timeout_seconds': 7,
            }
        )
    receipt = json.loads((output / 'cook-timeout.json').read_text())
    assert receipt['timeout_seconds'] == 7 and receipt['cook_completed'] is False
    assert not (output / 'cook.json').exists() and not (output / 'index.json').exists()


def test_cook_deadline_stops_its_owned_child_processes(tmp_path, monkeypatch):
    import subprocess
    import sys
    import time

    import psutil

    child_pid = tmp_path / 'child.pid'
    code = (
        'import subprocess,sys,time;from pathlib import Path;'
        'p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"]);'
        f'Path({str(child_pid)!r}).write_text(str(p.pid));time.sleep(60)'
    )
    process = _CookProcess([sys.executable], cwd=tmp_path)
    original_popen = subprocess.Popen

    def started(*args, **kwargs):
        parent = original_popen(*args, **kwargs)
        # This test checks descendant cleanup after a deadline. Ensure the fixture
        # has created its child before the two-second execution budget starts;
        # Python startup under parallel build/test load has its own bounded wait.
        deadline = time.monotonic() + 30
        while not child_pid.is_file() and parent.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        return parent

    monkeypatch.setattr(subprocess, 'Popen', started)
    with pytest.raises(subprocess.TimeoutExpired):
        process.execute([sys.executable, '-c', code], 2)
    assert process.process is None and process.state == 'Stopped'
    assert child_pid.is_file()
    try:
        child = psutil.Process(int(child_pid.read_text()))
        assert not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        pass
