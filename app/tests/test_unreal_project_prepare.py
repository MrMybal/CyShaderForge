"""Private project copies preserve inputs and refuse ambiguous/mutable sources."""

import importlib.util
import json
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, write_json, digest

spec = importlib.util.spec_from_file_location('cysf_prepare_project', ROOT / 'integrations/unreal/prepare_project.py')
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def inputs(tmp_path, modules=False):
    project = tmp_path / 'original/Game.uproject'
    descriptor = {'EngineAssociation': '5.5', 'Plugins': [{'Name': 'CommonUI', 'Enabled': True}]}
    if modules:
        descriptor['Modules'] = [{'Name': 'Game', 'Type': 'Runtime'}]
    write_json(project, descriptor)
    (project.parent / 'Content').mkdir()
    (project.parent / 'Content/Asset.uasset').write_bytes(b'private asset')
    (project.parent / 'Config').mkdir()
    (project.parent / 'Config/DefaultEngine.ini').write_bytes(b'[Settings]\r\nValue=1\r\n')
    engine = tmp_path / 'engine'
    write_json(engine / 'Engine/Build/Build.version', {'MajorVersion': 5, 'MinorVersion': 5})
    return project, engine


@pytest.mark.parametrize('modules', [False, True])
def test_private_copy_preserves_project_dependencies_and_configs(tmp_path, modules):
    project, engine = inputs(tmp_path, modules)
    before = {p.relative_to(project.parent): digest(p) for p in project.parent.rglob('*') if p.is_file()}
    destination = tmp_path / 'trial'
    receipt = trial.prepare(project, engine, destination)
    assert receipt['original_inputs_unchanged'] and receipt['generated_blueprint_host_module'] is not modules
    assert {p.relative_to(project.parent): digest(p) for p in project.parent.rglob('*') if p.is_file()} == before
    descriptor = json.loads((destination / project.name).read_text())
    assert descriptor['Plugins'] == [{'Name': 'CommonUI', 'Enabled': True}, {'Name': 'CyShaderForge', 'Enabled': True}]
    assert (destination / 'Config/DefaultEngine.ini').read_bytes() == (
        project.parent / 'Config/DefaultEngine.ini'
    ).read_bytes()
    assert (destination / 'Content/Asset.uasset').read_bytes() == b'private asset'
    if modules:
        assert descriptor['Modules'] == [{'Name': 'Game', 'Type': 'Runtime'}]
    else:
        assert (destination / 'Source/GameEditor.Target.cs').is_file()
    with pytest.raises(ValueError, match='new private'):
        trial.prepare(project, engine, destination)


@pytest.mark.parametrize('reason', ['nested', 'external-plugin', 'bridge-exists'])
def test_ambiguous_or_recursive_project_copy_is_rejected(tmp_path, reason):
    project, engine = inputs(tmp_path)
    destination = tmp_path / 'trial'
    if reason == 'nested':
        destination = project.parent / 'trial'
    elif reason == 'external-plugin':
        descriptor = json.loads(project.read_text())
        descriptor['AdditionalPluginDirectories'] = ['../external']
        write_json(project, descriptor)
    else:
        (project.parent / 'Plugins/CyShaderForge').mkdir(parents=True)
    with pytest.raises(ValueError):
        trial.prepare(project, engine, destination)
    assert not destination.exists()
