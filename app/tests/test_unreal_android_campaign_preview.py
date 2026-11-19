"""Next-run selection and bounded work previews; no physical device required."""

import json
from pathlib import Path

import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.jobs import RuntimeLock
from cyshaderforge import unreal_android_campaign as campaign
from cyshaderforge.project import digest, write_json
from test_unreal_android_campaign import setup as material_setup
from test_unreal_android_campaign_compute import setup as compute_setup, Renderer


def setup(root, monkeypatch):
    context, compute, engine = compute_setup(root / 'compute', monkeypatch)
    _, material = material_setup(root / 'material', monkeypatch)
    rows = [compute[0], material[0], compute[1], material[1]]
    destination = root / 'campaign'
    campaign.create(rows, destination)
    return context, destination, engine


def test_preview_verifies_mixed_inputs_and_work_without_device_or_ledger_mutation(tmp_path, monkeypatch):
    context, root, _ = setup(tmp_path, monkeypatch)
    from cyshaderforge import unreal_android_material as material, unreal_android_validation as compute

    def no_trial(*args, **kwargs):
        pytest.fail('Preview must not start a validation or device worker')

    monkeypatch.setattr(material, 'validate', no_trial)
    monkeypatch.setattr(compute, 'validate', no_trial)
    before = digest(root / 'campaign.json')
    first = campaign.preview(root, max_items=2)
    assert first['selected_ids'] == ['compute-good', 'good'] and first['deferred_count'] == 2
    assert first['processes'] == 6 and first['planned_readbacks'] == 38
    assert len(first['apks']) == 3 and first['apk_bytes'] == sum(i['bytes'] for i in first['apks'])
    assert first['inputs_verified'] and not first['device_checked'] and not first['compilation_required']
    assert not first['benchmarked'] and first['gain_claim'] is None
    assert [t['role'] for t in first['items'][0]['trials']] == ['baseline', 'candidate']
    assert [t['role'] for t in first['items'][1]['trials']] == ['baseline', 'candidate', 'probe', 'restored']
    full = campaign.preview(root)
    assert full['processes'] == 12 and full['planned_readbacks'] == 76 and len(full['apks']) == 4
    assert digest(root / 'campaign.json') == before
    assert first['state_sha256'] == full['state_sha256']


def test_preview_selection_matches_partial_run_and_terminal_rows_are_skipped(tmp_path, monkeypatch):
    context, root, engine = setup(tmp_path, monkeypatch)
    plan = campaign.preview(root, max_items=1)
    renderer = Renderer(engine)
    checked = campaign.run(context, root, renderer, max_items=1)
    assert checked['campaign']['items'][0]['state'] == 'passed'
    assert renderer.calls == ['compute-original', 'compute-good']
    remaining = campaign.preview(root)
    assert remaining['selected_ids'] == ['good', 'compute-bad', 'bad']
    assert remaining['items'][0]['action'] == 'skip_completed'
    assert remaining['state_sha256'] != plan['state_sha256']
    campaign.run(context, root, renderer)
    final = campaign.preview(root)
    assert final['selected_count'] == final['processes'] == final['planned_readbacks'] == final['apk_bytes'] == 0
    assert final['apks'] == [] and not final['requires_xr']


def test_errors_only_scheduled_with_explicit_retry(tmp_path, monkeypatch):
    context, root, engine = setup(tmp_path, monkeypatch)
    renderer = Renderer(engine)
    renderer.fail = ValueError('controlled error')
    campaign.run(context, root, renderer, max_items=1)
    ordinary = campaign.preview(root, max_items=1)
    assert ordinary['items'][0]['action'] == 'skip_error' and ordinary['selected_ids'] == ['good']
    retry = campaign.preview(root, max_items=1, retry_errors=True)
    assert retry['selected_ids'] == ['compute-good'] and retry['deferred_count'] == 3


def test_interrupted_attempt_can_be_previewed_without_recovery_mutation(tmp_path, monkeypatch):
    _, root, _ = setup(tmp_path, monkeypatch)
    state = json.loads((root / 'campaign.json').read_text())
    state['items'][0].update(
        state='running', attempts=[{'id': 'interrupted', 'origin': 'run', 'state': 'running', 'started': 'test'}]
    )
    write_json(root / 'campaign.json', state)
    before = digest(root / 'campaign.json')
    result = campaign.preview(root, max_items=1)
    assert result['selected_ids'] == ['compute-good'] and result['items'][0]['state'] == 'running'
    assert digest(root / 'campaign.json') == before


@pytest.mark.parametrize('limits', [{'max_items': 0}, {'max_items': 17}, {'max_items': True}, {'retry_errors': 1}])
def test_invalid_limits_rejected(tmp_path, monkeypatch, limits):
    _, root, _ = setup(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        campaign.preview(root, **limits)


def test_preview_checks_export_integrity_and_writer_lock(tmp_path, monkeypatch):
    _, root, _ = setup(tmp_path, monkeypatch)
    lock = RuntimeLock(root / 'campaign.lock.sqlite3')
    try:
        with pytest.raises(CyToolError):
            campaign.preview(root)
    finally:
        lock.close()
    campaign.export(root, tmp_path / 'export')
    preview = campaign.preview(tmp_path / 'export')
    before = digest(tmp_path / 'export/checksums.json')
    assert campaign.preview(tmp_path / 'export')['state_sha256'] == preview['state_sha256']
    assert digest(tmp_path / 'export/checksums.json') == before
    apk = next((tmp_path / 'export/apks').glob('*.apk'))
    apk.write_bytes(b'changed')
    with pytest.raises(ValueError):
        campaign.preview(tmp_path / 'export')


def test_xr_requirement_is_only_reported_for_selected_rows(tmp_path, monkeypatch):
    _, material = material_setup(tmp_path / 'material', monkeypatch)
    material[1]['xr'] = True
    root = tmp_path / 'campaign'
    campaign.create(material, root)
    assert not campaign.preview(root, max_items=1)['requires_xr']
    assert campaign.preview(root)['requires_xr']
