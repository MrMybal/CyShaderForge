import json
from pathlib import Path

import pytest

from cyshaderforge.app_paths import APP_ID, storage_paths, saved_project_path, restored_project_path


def portable(root, **changes):
    engine = root / '_cyinstall'
    engine.mkdir(parents=True)
    (engine / 'portable.json').write_text(json.dumps({'portable_format': 1, 'app_id': APP_ID}))
    receipt = {'app_id': APP_ID, 'portable': True, 'install_dir': '.',
               'paths': {'config': 'data/settings', 'data': 'data', 'cache': 'data/cache', 'logs': 'data/logs'}}
    receipt.update(changes)
    (engine / 'app-install.json').write_text(json.dumps(receipt))


def test_existing_checkout_and_installed_paths_stay_stable(tmp_path):
    environment = {'APPDATA': str(tmp_path / 'roaming'), 'LOCALAPPDATA': str(tmp_path / 'local')}
    assert storage_paths(tmp_path, environment) == (False, False, tmp_path / 'data/settings', tmp_path / 'data')
    (tmp_path / 'app').mkdir()
    (tmp_path / 'app/.cyinstaller-managed').touch()
    assert storage_paths(tmp_path, environment) == (
        True, False, tmp_path / 'roaming/CyberAlien/CyShaderForge', tmp_path / 'local/CyberAlien/CyShaderForge')


def test_portable_follows_its_folder_and_isolates_other_copies(tmp_path):
    first, second = tmp_path / 'première copie', tmp_path / 'second'
    portable(first)
    portable(second)
    assert storage_paths(first) == (True, True, first / 'data/settings', first / 'data')
    moved = tmp_path / 'déplacée #1'
    first.rename(moved)
    assert storage_paths(moved)[2:] == (moved / 'data/settings', moved / 'data')
    assert storage_paths(second)[2:] == (second / 'data/settings', second / 'data')


def test_generation_configuration_keeps_local_projects_relocatable(tmp_path):
    root = tmp_path / 'before'
    project = root / 'data/projects/MyShader/project.cysf.json'
    saved = saved_project_path(str(project), root, True)
    assert saved == './data/projects/MyShader/project.cysf.json'
    moved = tmp_path / 'after'
    assert restored_project_path(saved, moved, True) == str(moved / 'data/projects/MyShader/project.cysf.json')
    external = str(tmp_path / 'external/project.cysf.json')
    assert saved_project_path(external, root, True) == external
    with pytest.raises(ValueError):
        restored_project_path('../outside.json', root, True)


@pytest.mark.parametrize('changes', [
    {'app_id': 'another.app'}, {'install_dir': 'C:/elsewhere'}, {'portable': False},
    {'paths': {'config': '../outside', 'data': 'data', 'cache': 'data/cache', 'logs': 'data/logs'}},
])
def test_invalid_portable_receipt_cannot_fall_back_to_another_installation(tmp_path, changes):
    portable(tmp_path, **changes)
    with pytest.raises(ValueError):
        storage_paths(tmp_path)
