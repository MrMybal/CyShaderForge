"""Copy an existing project into a private trial workspace, retaining its content/config.

No original file is changed. Receipts contain file hashes, never configuration contents.
Generated editor targets are needed only for blueprint-only projects to build the bridge.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat


def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare(project, engine, destination):
    project = Path(project).resolve()
    engine = Path(engine).resolve()
    destination = Path(destination).resolve()
    root = project.parent
    if project.suffix.lower() != '.uproject' or not project.is_file():
        raise ValueError('Expected an existing .uproject')
    if destination == root or root in destination.parents or destination in root.parents:
        raise ValueError('The private trial must be outside the original project tree')
    if destination.exists():
        raise ValueError('Choose a new private trial directory')
    version = json.loads((engine / 'Engine/Build/Build.version').read_text(encoding='utf-8-sig'))
    if version.get('MajorVersion') != 5 or version.get('MinorVersion') not in range(5, 9):
        raise ValueError('Unreal 5.5 through 5.8 is required')
    descriptor = json.loads(project.read_text(encoding='utf-8-sig'))
    if descriptor.get('AdditionalPluginDirectories'):
        raise ValueError('External plugin directories must first be vendored into the private project')
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', project.stem):
        raise ValueError('Project name must be a C++ identifier')
    inputs = {project.name: sha(project)}
    excluded = {'Saved', 'Intermediate', 'DerivedDataCache', '.git', '.vs', '__pycache__'}
    files = []
    for folder in ('Content', 'Config', 'Source', 'Plugins', 'Build', 'Resources'):
        source = root / folder
        if not source.exists():
            continue
        for file in source.rglob('*'):
            relative = file.relative_to(root)
            if any(part in excluded for part in relative.parts):
                continue
            if file.is_symlink() or getattr(file.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('Linked project inputs must be copied explicitly: ' + str(relative))
            if file.is_file():
                files.append((relative, file))
                inputs[relative.as_posix()] = sha(file)
    if (root / 'Plugins/CyShaderForge').exists():
        raise ValueError('An existing CyShaderForge plugin requires an explicit upgrade before preparing a trial')
    destination.mkdir(parents=True)
    for relative, source in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if sha(target) != inputs[relative.as_posix()]:
            raise ValueError('An input changed during copying')
    descriptor['EngineAssociation'] = str(engine)
    descriptor.setdefault('Plugins', []).append({'Name': 'CyShaderForge', 'Enabled': True})
    generated = not descriptor.get('Modules')
    if generated:
        descriptor['Modules'] = [{'Name': 'CysfProjectHost', 'Type': 'Runtime', 'LoadingPhase': 'Default'}]
        source = destination / 'Source'
        module = source / 'CysfProjectHost'
        module.mkdir(parents=True)
        (module / 'CysfProjectHost.Build.cs').write_text(
            'using UnrealBuildTool;\npublic class CysfProjectHost : ModuleRules { public CysfProjectHost(ReadOnlyTargetRules Target) : base(Target) { PublicDependencyModuleNames.Add("Core"); } }\n',
            encoding='utf8',
        )
        (module / 'CysfProjectHost.cpp').write_text(
            '#include "Modules/ModuleManager.h"\nIMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl, CysfProjectHost, "CysfProjectHost");\n',
            encoding='utf8',
        )
        (source / (project.stem + 'Editor.Target.cs')).write_text(
            'using UnrealBuildTool;\npublic class '
            + project.stem
            + 'EditorTarget : TargetRules { public '
            + project.stem
            + 'EditorTarget(TargetInfo Target) : base(Target) { Type=TargetType.Editor; DefaultBuildSettings=BuildSettingsVersion.Latest; IncludeOrderVersion=EngineIncludeOrderVersion.Latest; ExtraModuleNames.Add("CysfProjectHost"); } }\n',
            encoding='utf8',
        )
    plugin = Path(__file__).resolve().parent / 'CyShaderForge'
    target = destination / 'Plugins/CyShaderForge'
    shutil.copytree(
        plugin,
        target,
        ignore=shutil.ignore_patterns('Binaries', 'Intermediate', 'Saved'),
        copy_function=shutil.copyfile,
    )
    trial = destination / project.name
    trial.write_text(json.dumps(descriptor, indent=2) + '\n', encoding='utf8')
    if any(sha(root / relative) != expected for relative, expected in inputs.items()):
        raise ValueError('An original input changed during preparation')
    receipt = {
        'schemaVersion': 1,
        'original_project': str(project),
        'project': str(trial),
        'engine': str(engine),
        'engine_build': version,
        'original_inputs': inputs,
        'original_inputs_unchanged': True,
        'generated_blueprint_host_module': generated,
        'project_sha256': sha(trial),
        'configuration_preserved': True,
        'performance_claim': False,
    }
    (destination / 'project-preparation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf8')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', required=True)
    parser.add_argument('--engine', required=True)
    parser.add_argument('--destination', required=True)
    args = parser.parse_args()
    result = prepare(args.project, args.engine, args.destination)
    print(json.dumps({key: value for key, value in result.items() if key != 'original_inputs'}, indent=2))
