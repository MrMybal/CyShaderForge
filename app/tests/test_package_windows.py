import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('package_windows', ROOT / 'app/scripts/package_windows.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


@pytest.fixture
def previous(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    for name in ('README.md', 'README.fr.md', 'CHANGELOG.md', 'app/scripts/package_windows.py',
                 'app/docs/CYINSTALLER.md', 'Documentation/Documentation.html'):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('updated documentation', encoding='utf-8')
    monkeypatch.setattr(package, 'ROOT', source)
    release = tmp_path / 'release'
    release.mkdir()
    archive = release / 'payload.zip'
    with ZipFile(archive, 'w') as z:
        z.writestr('pyproject.toml', '[project]\nversion = "0.20.0"\n')
        z.writestr('CyShaderForge.exe', b'validated executable\x00\xff')
        z.writestr('runtime/python/python311.zip', b'unchanged Python runtime')
        z.writestr('app/desktop.py', 'validated application code')
        z.writestr('README.md', 'old documentation')
    manifest = json.loads((ROOT / '.cyinstaller/cyinstaller.json').read_text(encoding='utf-8'))
    update = {'app_id': manifest['app']['id'], 'version': '0.20.0', 'signing': manifest['signing'],
              'assets': {'win-x64': {'payload': {'file': archive.name}}}}
    def save():
        update['assets']['win-x64']['payload'].update(
            size=archive.stat().st_size, sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
        (release / 'update.json').write_text(json.dumps(update), encoding='utf-8')
    save()
    return release, archive, manifest, update, save


def test_repack_preserves_program_and_runtime_bytes(previous, tmp_path):
    release, archive, manifest, _, _ = previous
    destination = tmp_path / 'stage'
    package.restage_release(destination, release, '0.20.0', manifest)
    with ZipFile(archive) as z:
        for name in ('CyShaderForge.exe', 'runtime/python/python311.zip', 'app/desktop.py'):
            assert (destination / name).read_bytes() == z.read(name)
    assert (destination / 'README.md').read_text() == 'updated documentation'


def test_repack_rejects_tampered_payload_before_creating_stage(previous, tmp_path):
    release, archive, manifest, _, _ = previous
    with archive.open('ab') as stream:
        stream.write(b'tampered')
    with pytest.raises(ValueError, match='checksum'):
        package.restage_release(tmp_path / 'stage', release, '0.20.0', manifest)
    assert not (tmp_path / 'stage').exists()


@pytest.mark.parametrize('field,value', [('version', '0.21.0'), ('app_id', 'another.product'),
                                        ('signing', {'mode': 'ed25519'})])
def test_repack_rejects_different_contract(previous, tmp_path, field, value):
    release, _, manifest, update, save = previous
    update[field] = value
    save()
    with pytest.raises(ValueError):
        package.restage_release(tmp_path / 'stage', release, '0.20.0', manifest)


@pytest.mark.parametrize('name', ['../escape.exe', 'C:/escape.exe', '..\\escape.exe'])
def test_repack_rejects_unsafe_archive_paths(previous, tmp_path, name):
    release, archive, manifest, _, save = previous
    with ZipFile(archive, 'a') as z:
        z.writestr(name, b'outside')
    save()
    with pytest.raises(ValueError, match='Unsafe'):
        package.restage_release(tmp_path / 'stage', release, '0.20.0', manifest)
    assert not (tmp_path / 'stage').exists()


def test_repack_does_not_overwrite_existing_stage(previous, tmp_path):
    release, _, manifest, _, _ = previous
    destination = tmp_path / 'stage'
    destination.mkdir()
    sentinel = destination / 'personal.txt'
    sentinel.write_text('keep')
    with pytest.raises(FileExistsError):
        package.restage_release(destination, release, '0.20.0', manifest)
    assert sentinel.read_text() == 'keep'


def test_installer_contract_preserves_parent_and_custom_choice():
    manifest = json.loads((ROOT / '.cyinstaller/cyinstaller.json').read_text(encoding='utf-8'))
    package.validate_product(manifest)
    assert manifest['install']['default_dir']['user'] == '{programs}/CyShaderForge'
    for mutation in ('name', 'directory', 'choice', 'shortcut'):
        invalid = copy.deepcopy(manifest)
        if mutation == 'name':
            invalid['app']['name'] += '-CyInstaller'
        elif mutation == 'directory':
            invalid['install']['default_dir']['user'] += '-CyInstaller'
        elif mutation == 'choice':
            invalid['install']['allow_custom_dir'] = False
        else:
            invalid['integration']['shortcuts'][0]['name'] += '-Setup'
        with pytest.raises(ValueError):
            package.validate_product(invalid)
