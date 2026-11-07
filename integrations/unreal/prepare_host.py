"""Prepare a fresh private Unreal host with version-specific plugin build outputs."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


def prepare(engine, destination, *, harness=False, minimal=False, android=False, xr=False, mobile_hdr=False):
    if xr and not android:
        raise ValueError('The XR qualification fixture currently requires Android')
    if mobile_hdr and not android:
        raise ValueError('The mobile HDR qualification profile requires Android')
    engine = Path(engine).resolve()
    destination = Path(destination).resolve()
    version = json.loads((engine / 'Engine/Build/Build.version').read_text(encoding='utf-8-sig'))
    if version.get('MajorVersion') != 5 or version.get('MinorVersion') not in range(5, 9):
        raise ValueError('Unreal 5.5 through 5.8 is required')
    if destination.exists():
        raise ValueError('Choose a new private host directory; existing projects are never overwritten')
    base = Path(__file__).resolve().parent
    original = base / 'Host'
    destination.mkdir(parents=True)
    for folder in ('Source', 'Config', 'Content'):
        if (original / folder).exists():
            shutil.copytree(original / folder, destination / folder, copy_function=shutil.copyfile)
    config = destination / 'Config/DefaultEngine.ini'
    template = destination / 'Config/DefaultEngine.example.ini'
    if not config.exists() and template.is_file():
        shutil.copyfile(template, config)
    if template.is_file():
        template.unlink()
    # The host is a test fixture; editor file-server credentials have no role here.
    for config in (destination / 'Config').glob('*.ini'):
        section = ''
        kept = []
        for line in config.read_text(encoding='utf-8-sig').splitlines(True):
            if line.lstrip().startswith('['):
                section = line.strip()
            if 'AndroidFileServer' in section and line.split('=', 1)[0].strip() == 'SecurityToken':
                continue
            kept.append(line)
        config.write_text(''.join(kept), encoding='utf8', newline='')
    project = json.loads((original / 'ShaderForgeHost.uproject').read_text(encoding='utf-8-sig'))
    project.update(EngineAssociation=str(engine), AdditionalPluginDirectories=[])
    if minimal:
        project['DisableEnginePluginsByDefault'] = True
    project['Plugins'] = [
        p for p in project.get('Plugins', []) if p['Name'] not in ('CyShaderForge', 'CyShaderForgeHarness')
    ]
    project['Plugins'].append({'Name': 'CyShaderForge', 'Enabled': True})
    for name in ('CyShaderForge', *(['CyShaderForgeHarness'] if harness else [])):
        plugin = base / name
        target = destination / 'Plugins' / name
        for folder in ('Source', 'Shaders'):
            shutil.copytree(plugin / folder, target / folder, copy_function=shutil.copyfile)
        shutil.copyfile(plugin / (name + '.uplugin'), target / (name + '.uplugin'))
    if harness:
        project['Plugins'].append({'Name': 'CyShaderForgeHarness', 'Enabled': True})
    if xr:
        project['Plugins'].extend(
            [{'Name': 'OpenXR', 'Enabled': True}, {'Name': 'OpenXRHandTracking', 'Enabled': True}]
        )
    if android:
        project['Plugins'].append({'Name': 'AndroidPermission', 'Enabled': True})
        (destination / 'Config/DefaultDeviceProfiles.ini').write_text(
            '''[CyShaderForgeQuest DeviceProfile]
DeviceType=Android
BaseProfileName=Android_High
+CVars=r.Android.DisableVulkanSupport=0
+CVars=r.Android.DisableVulkanSM5Support=1
+CVars=r.Android.SupportsTimestampQueries=1
''',
            encoding='utf8',
        )
        config = destination / 'Config/DefaultEngine.ini'
        with config.open('a', encoding='utf8') as stream:
            stream.write(
                '''
[/Script/AndroidRuntimeSettings.AndroidRuntimeSettings]
PackageName=org.cyshaderforge.quest.validation
bPackageDataInsideApk=True
bBuildForArm64=True
bBuildForX8664=False
bBuildForES31=False
bSupportsVulkan=True
bSupportsVulkanSM5=False
bPackageForMetaQuest=True
bUseExternalFilesDir=True
bPublicLogFiles=True
bEnableBundle=False
MinSDKVersion=29
TargetSDKVersion=34

[/Script/Engine.RendererSettings]
'''
                + ('r.MobileHDR=True\nvr.MobileMultiView=False\n' if mobile_hdr else 'r.MobileHDR=False\n')
                + '''

[/Script/AndroidFileServerEditor.AndroidFileServerRuntimeSettings]
bEnablePlugin=False
'''
            )
    file = destination / 'ShaderForgeHost.uproject'
    file.write_text(json.dumps(project, indent=2) + '\n', encoding='utf8')
    for target in (destination / 'Source').glob('*.Target.cs'):
        text = target.read_text(encoding='utf-8-sig').replace('BuildSettingsVersion.V5', 'BuildSettingsVersion.Latest')
        if 'IncludeOrderVersion =' not in text:
            text = text.replace(
                'ExtraModuleNames.Add', 'IncludeOrderVersion = EngineIncludeOrderVersion.Latest; ExtraModuleNames.Add'
            )
        target.write_text(text, encoding='utf8')
    receipt = {
        'schemaVersion': 1,
        'engine': str(engine),
        'engine_build': version,
        'project': str(file),
        'harness_enabled': harness,
        'minimal_engine_plugins': minimal,
        'installed_engine_modified': False,
        'android': android,
        'openxr': xr,
        'mobile_hdr': mobile_hdr,
        'android_package': 'org.cyshaderforge.quest.validation' if android else None,
        'project_sha256': hashlib.sha256(file.read_bytes()).hexdigest(),
    }
    (destination / 'host-preparation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf8')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', required=True)
    parser.add_argument('--destination', required=True)
    parser.add_argument('--harness', action='store_true')
    parser.add_argument('--minimal', action='store_true')
    parser.add_argument('--android', action='store_true')
    parser.add_argument('--xr', action='store_true')
    parser.add_argument('--mobile-hdr', action='store_true')
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(
                args.engine,
                args.destination,
                harness=args.harness,
                minimal=args.minimal,
                android=args.android,
                xr=args.xr,
                mobile_hdr=args.mobile_hdr,
            ),
            indent=2,
        )
    )
