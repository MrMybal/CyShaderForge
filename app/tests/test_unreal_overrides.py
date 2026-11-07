"""Synthetic scene evidence and reversible project file transactions; no cook/GPU claim."""

import copy
import hashlib
import json
from pathlib import Path
import pytest
from cyshaderforge import unreal_overrides as overrides, unreal_scene
from cyshaderforge.project import digest, write_json
from test_unreal_scene import readbacks


def staged(root, *, state='host_validated'):
    root.mkdir()
    (root / 'sources').mkdir()
    (root / 'sources/main.hlsl').write_text('equivalent')
    original = hashlib.sha256(b'original').hexdigest()
    candidate = digest(root / 'sources/main.hlsl')
    context = 'c' * 64
    scene, receipt = readbacks(root / 'evidence')
    request = json.loads((root / 'evidence/request.json').read_text())
    request.update(context_id=context, baseline={'source_sha256': original}, candidate={'source_sha256': candidate})
    write_json(root / 'evidence/request.json', request)
    receipt['request_sha256'] = digest(root / 'evidence/request.json')
    write_json(root / 'evidence/scene-readbacks.json', receipt)
    checked = unreal_scene.check(root / 'evidence', receipt, scene, receipt['request_sha256'])
    assert checked['passed']
    write_json(root / 'evidence/assessment.json', checked)
    write_json(
        root / 'evidence/checksums.json',
        {
            p.relative_to(root / 'evidence').as_posix(): digest(p)
            for p in sorted((root / 'evidence').rglob('*'))
            if p.is_file()
        },
    )
    row = {
        'context_id': context,
        'engine_version': scene['engine_version'],
        'original_sha256': original,
        'candidate_sha256': candidate,
        'source': 'sources/main.hlsl',
        'state': state,
        'variant': 'synthetic',
        'validation': {
            'id': 'synthetic',
            'root': 'evidence',
            'checksums_sha256': digest(root / 'evidence/checksums.json'),
            'workload_id': 'unreal_scene_v1',
        },
    }
    write_json(root / 'overrides.json', {'schemaVersion': 1, 'overrides': [row]})
    write_json(root / 'receipt.json', {'cook_enabled': False, 'cook_tested': False})
    reindex(root)
    return row


def reindex(root):
    write_json(
        root / 'checksums.json',
        {
            p.relative_to(root).as_posix(): digest(p)
            for p in sorted(root.rglob('*'))
            if p.is_file() and p != root / 'checksums.json'
        },
    )


def project(root):
    root.mkdir()
    file = root / 'Host.uproject'
    file.write_text('{}')
    return file


def test_project_overlay_install_and_rollback_preserve_packages(tmp_path):
    row = staged(tmp_path / 'package')
    host = project(tmp_path / 'host')
    result = overrides.install(tmp_path / 'package', host, row['engine_version'])
    assert result['installed'] and not result['cook_tested']
    manifest = json.loads(Path(result['manifest']).read_text())
    installed = manifest['overrides'][0]
    assert installed['source'].startswith('packages/') and installed['validation']['root'].startswith('packages/')
    source = host.parent / 'Config/CyShaderForge' / installed['source']
    assert digest(source) == row['candidate_sha256']
    undone = overrides.rollback(host, result['transaction'])
    assert undone['restored'] and source.exists()
    assert not Path(result['manifest']).exists() and (Path(result['directory']) / 'rollback.json').exists()
    with pytest.raises(ValueError, match='already'):
        overrides.rollback(host, result['transaction'])


def test_other_contexts_and_exact_manifest_bytes_are_restored(tmp_path):
    row = staged(tmp_path / 'package')
    host = project(tmp_path / 'host')
    manifest = host.parent / 'Config/CyShaderForge/overrides.json'
    manifest.parent.mkdir(parents=True)
    before = b'{"schemaVersion":1,"overrides":[{"context_id":"other","source":"keep.hlsl"}]}\n'
    manifest.write_bytes(before)
    result = overrides.install(tmp_path / 'package', host, row['engine_version'])
    value = json.loads(manifest.read_text())
    assert value['overrides'][0]['source'] == 'keep.hlsl' and len(value['overrides']) == 2
    overrides.rollback(host, result['transaction'])
    assert manifest.read_bytes() == before


def test_rollback_refuses_to_erase_later_user_changes(tmp_path):
    row = staged(tmp_path / 'package')
    host = project(tmp_path / 'host')
    result = overrides.install(tmp_path / 'package', host, row['engine_version'])
    file = Path(result['manifest'])
    file.write_text('user changes')
    with pytest.raises(ValueError, match='later edits'):
        overrides.rollback(host, result['transaction'])
    assert file.read_text() == 'user changes'


def test_override_without_scene_evidence_installs_with_identity_checks(tmp_path):
    # Scene evidence is optional; installation still verifies hashes and the engine build.
    row = staged(tmp_path / 'package', state='validation_only')
    host = project(tmp_path / 'host')
    receipt = overrides.install(tmp_path / 'package', host, row['engine_version'])
    installed = json.loads((host.parent / 'Config/CyShaderForge/overrides.json').read_text(encoding='utf-8'))
    assert [r['state'] for r in installed['overrides']] == ['validation_only']
    assert receipt['installed'] and installed['overrides'][0]['context_id'] == row['context_id']


def test_wrong_engine_build_is_rejected_before_writing_project(tmp_path):
    staged(tmp_path / 'package')
    host = project(tmp_path / 'host')
    with pytest.raises(ValueError, match='exact engine'):
        overrides.install(tmp_path / 'package', host, '5.6.0-1')
    assert not (host.parent / 'Config').exists()


@pytest.mark.parametrize(
    'file', ['sources/main.hlsl', 'evidence/probe-front.rgba32f', 'evidence/request.json', 'evidence/scene/map.umap']
)
def test_tampered_package_never_installs(tmp_path, file):
    row = staged(tmp_path / 'package')
    host = project(tmp_path / 'host')
    (tmp_path / 'package' / file).write_bytes(b'changed')
    with pytest.raises((ValueError, KeyError)):
        overrides.install(tmp_path / 'package', host, row['engine_version'])
    assert not (host.parent / 'Config').exists()


def test_reindexed_wrong_candidate_source_identity_is_rejected(tmp_path):
    row = staged(tmp_path / 'package')
    file = tmp_path / 'package/overrides.json'
    value = json.loads(file.read_text())
    value['overrides'][0]['context_id'] = 'b' * 64
    write_json(file, value)
    reindex(tmp_path / 'package')
    with pytest.raises(ValueError, match='validated source'):
        overrides.package(tmp_path / 'package')


def test_reindexed_false_probe_evidence_is_independently_recomputed(tmp_path):
    staged(tmp_path / 'package')
    evidence = tmp_path / 'package/evidence'
    receipt = json.loads((evidence / 'scene-readbacks.json').read_text())
    probe = next(r for r in receipt['outputs'] if r['phase'] == 'probe' and r['id'] == 'front')
    reference = next(r for r in receipt['outputs'] if r['phase'] == 'baseline' and r['id'] == 'front')
    (evidence / probe['file']).write_bytes((evidence / reference['file']).read_bytes())
    probe['sha256'] = digest(evidence / probe['file'])
    write_json(evidence / 'scene-readbacks.json', receipt)
    write_json(
        evidence / 'checksums.json',
        {
            p.relative_to(evidence).as_posix(): digest(p)
            for p in sorted(evidence.rglob('*'))
            if p.is_file() and p.name != 'checksums.json'
        },
    )
    manifest = json.loads((tmp_path / 'package/overrides.json').read_text())
    manifest['overrides'][0]['validation']['checksums_sha256'] = digest(evidence / 'checksums.json')
    write_json(tmp_path / 'package/overrides.json', manifest)
    reindex(tmp_path / 'package')
    with pytest.raises(ValueError, match='did not pass'):
        overrides.package(tmp_path / 'package')


def test_unindexed_or_escaping_source_is_rejected(tmp_path):
    staged(tmp_path / 'package')
    file = tmp_path / 'package/overrides.json'
    value = json.loads(file.read_text())
    value['overrides'][0]['source'] = '../escape.hlsl'
    write_json(file, value)
    reindex(tmp_path / 'package')
    with pytest.raises(ValueError):
        overrides.package(tmp_path / 'package')


def test_duplicate_context_is_rejected(tmp_path):
    staged(tmp_path / 'package')
    file = tmp_path / 'package/overrides.json'
    value = json.loads(file.read_text())
    value['overrides'].append(copy.deepcopy(value['overrides'][0]))
    write_json(file, value)
    reindex(tmp_path / 'package')
    with pytest.raises(ValueError, match='Duplicate'):
        overrides.package(tmp_path / 'package')
