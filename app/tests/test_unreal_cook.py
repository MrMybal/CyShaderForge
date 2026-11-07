"""Cook audit decisions and input bounds. Synthetic files; no native cook claim."""

import json
import re
from types import SimpleNamespace
from pathlib import Path
import pytest
from cyshaderforge.unreal_cook import validate_request, summarize
from cyshaderforge.project import write_json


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

    def native_cook(command, **kwargs):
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
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr('cyshaderforge.unreal_cook.subprocess.run', native_cook)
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
