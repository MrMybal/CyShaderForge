"""Installation files and per-user writable paths."""

import os
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_ID = 'mrmybal.cyshaderforge'


def storage_paths(root, environment=None):
    """Resolve this copy's storage before UI, jobs or logging are initialized."""
    root = Path(root).resolve()
    environment = os.environ if environment is None else environment
    engine = root / '_cyinstall'
    marker = engine / 'portable.json'
    managed = (root / 'app/.cyinstaller-managed').is_file()
    if marker.exists():
        if not engine.resolve().is_relative_to(root):
            raise ValueError('The portable engine directory escapes this application.')
        portable = json.loads(marker.read_text(encoding='utf-8'))
        receipt = json.loads((engine / 'app-install.json').read_text(encoding='utf-8'))
        if (portable.get('portable_format') != 1 or portable.get('app_id') != APP_ID
                or receipt.get('app_id') != APP_ID or receipt.get('portable') is not True
                or receipt.get('install_dir') != '.'):
            raise ValueError('The portable CyInstaller receipt does not match CyShaderForge.')

        def local(name):
            value = receipt['paths'][name]
            relative = Path(value)
            if not value or relative.is_absolute() or relative.drive or '..' in relative.parts:
                raise ValueError('Invalid portable storage path: ' + name)
            resolved = (root / relative).resolve()
            if resolved == root or not resolved.is_relative_to(root):
                raise ValueError('Portable storage escapes this application: ' + name)
            return resolved

        # Validate every declared storage path, including existing junctions.
        paths = {name: local(name) for name in ('config', 'data', 'cache', 'logs')}
        return True, True, paths['config'], paths['data']
    if managed:
        return (True, False,
                Path(environment['APPDATA']) / 'CyberAlien/CyShaderForge',
                Path(environment['LOCALAPPDATA']) / 'CyberAlien/CyShaderForge')
    return False, False, root / 'data/settings', root / 'data'


MANAGED, PORTABLE, CONFIG_DIR, DATA_DIR = storage_paths(ROOT)


def saved_project_path(value, root=ROOT, portable=PORTABLE):
    path = Path(value).resolve()
    if portable and path.is_relative_to(Path(root).resolve()):
        return './' + path.relative_to(Path(root).resolve()).as_posix()
    return value


def restored_project_path(value, root=ROOT, portable=PORTABLE):
    path = Path(value)
    if portable and not path.is_absolute():
        path = (Path(root) / path).resolve()
        if not path.is_relative_to(Path(root).resolve()):
            raise ValueError('The relative portable project path escapes this copy.')
        return str(path)
    return value
