"""Run the actual packaging script against a tiny fake UAT; no engine build or device is used."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cyshaderforge.project import digest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(os.name != 'nt', reason='Windows PowerShell/batch argument forwarding')
@pytest.mark.parametrize('shell_name', ['pwsh', 'powershell'])
@pytest.mark.parametrize('mode', ['valid', 'missing', 'invalid-rules'])
def test_android_build_forwards_cook_audit_and_never_receipts_an_unaudited_apk(tmp_path, shell_name, mode):
    shell = shutil.which(shell_name)
    if not shell:
        pytest.skip(shell_name + ' is not installed')
    engine = tmp_path / 'engine with spaces'
    sdk, ndk, java = (tmp_path / n for n in ('sdk', 'ndk', 'java'))
    output = tmp_path / 'package with spaces'
    host = tmp_path / 'host/Game.uproject'
    for file in (
        engine / 'Engine/Binaries/Win64/UnrealPak.exe',
        sdk / 'platforms/android-34/android.jar',
        ndk / 'source.properties',
        java / 'bin/java.exe',
        host,
    ):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('Pkg.Revision = synthetic' if file.name == 'source.properties' else '{}')
    version = engine / 'Engine/Build/Build.version'
    version.parent.mkdir(parents=True, exist_ok=True)
    version.write_text(json.dumps({'MajorVersion': 5, 'MinorVersion': 5, 'PatchVersion': 4}))
    fake = tmp_path / 'fake_uat.py'
    fake.write_text(
        '''import json,os,sys,zipfile
from pathlib import Path
root=Path(os.environ['CYSF_TEST_PACKAGE_OUTPUT'])
mode=os.environ['CYSF_TEST_AUDIT_MODE']
(root/'forwarded-args.json').write_text(json.dumps(sys.argv[1:]))
options=next(a.split('=',1)[1] for a in sys.argv[1:] if a.startswith('-AdditionalCookerOptions='))
expected='-CysfAuditDir="'+str(root/'audit')+'"'
assert expected in options,repr(options)
assert '-CysfFreshShaderKey' in options
audit=root/'audit'
if mode!='missing':
 audit.mkdir()
 def write(name,value):(audit/name).write_text(json.dumps(value))
 write('session.json',{'engine_version':'5.5.4-0+UE5','cook':True,'engine_hooks_compiled':True,
   'preprocess_available':True,'platform_rules':{},'material_code':{'SF_VULKAN_ES31_ANDROID':1},
   'loaded_overrides':[],'rejected_overrides':[]})
 write('overrides-status.json',{'schemaVersion':1,'applied':[],'unapplied':[],'rejected':0})
 write('rules-status.json',{'schemaVersion':1,'SF_VULKAN_ES31_ANDROID/material-code':
   {'applied':3 if mode=='valid' else -1,'skipped':{'not applicable':2}}})
archive=root/'archive/Android_ASTC';archive.mkdir(parents=True)
with zipfile.ZipFile(archive/'Game.apk','w') as z:z.writestr('assets/main.obb.png',b'synthetic cooked data')
''',
        encoding='utf-8',
    )
    uat = engine / 'Engine/Build/BatchFiles/RunUAT.bat'
    uat.parent.mkdir(parents=True, exist_ok=True)
    uat.write_text(f'@echo off\n"{sys.executable}" "{fake}" %*\nexit /b %ERRORLEVEL%\n')
    env = dict(
        os.environ,
        CYSF_TEST_PACKAGE_OUTPUT=str(output),
        CYSF_TEST_AUDIT_MODE=mode,
        PYTHONPATH=str(ROOT / 'app') + os.pathsep + os.environ.get('PYTHONPATH', ''),
    )
    # A Python test launched from pwsh inherits its module search path. Let each
    # PowerShell edition load its own built-in modules.
    env.pop('PSModulePath', None)
    result = subprocess.run(
        [
            shell,
            '-NoProfile',
            '-NonInteractive',
            '-ExecutionPolicy',
            'Bypass',
            '-File',
            str(ROOT / 'integrations/unreal/build_android.ps1'),
            '-Engine',
            str(engine),
            '-HostProject',
            str(host),
            '-Destination',
            str(output),
            '-Sdk',
            str(sdk),
            '-Ndk',
            str(ndk),
            '-Java',
            str(java),
            '-Python',
            sys.executable,
            '-SkipBuild',
        ],
        env=env,
        capture_output=True,
        text=True,
        errors='replace',
        timeout=45,
    )
    forwarded = json.loads((output / 'forwarded-args.json').read_text())
    options = next(a.split('=', 1)[1] for a in forwarded if a.startswith('-AdditionalCookerOptions='))
    assert '-CysfAuditDir="' + str(output / 'audit') + '"' in options
    assert '-CysfFreshShaderKey' in options
    if mode == 'valid':
        assert result.returncode == 0, (
            result.stdout + result.stderr + (output / 'package.engine.log').read_text(errors='replace')
        )
        receipt = json.loads((output / 'package.json').read_text(encoding='utf-8-sig'))
        summary = output / receipt['cook_audit']
        assert digest(summary) == receipt['cook_audit_sha256']
        assert json.loads(summary.read_text())['rules_applied_total'] == 3
        assert receipt['runtime_validated'] is False and receipt['benchmarked'] is False
    else:
        assert result.returncode != 0
        assert not (output / 'package.json').exists()


def test_package_sdk_refuses_an_audit_changed_after_packaging(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from cyshaderforge import unreal_android_package as package
    from cyshaderforge.project import write_json

    engine, host, output = tmp_path / 'engine', tmp_path / 'host/Game.uproject', tmp_path / 'output'
    write_json(engine / 'Engine/Build/Build.version', {'MajorVersion': 5, 'MinorVersion': 5, 'PatchVersion': 4})
    write_json(host, {})
    monkeypatch.setattr(package.shutil, 'which', lambda name: 'synthetic-powershell')

    def package_then_tamper(command, **kwargs):
        assert ' -Python ' in command[-1]
        write_json(output / 'cook-audit.json', {'rules_applied_total': 2})
        write_json(
            output / 'package.json',
            {'cook_audit': 'cook-audit.json', 'cook_audit_sha256': digest(output / 'cook-audit.json')},
        )
        write_json(output / 'cook-audit.json', {'rules_applied_total': 200})
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(package.subprocess, 'run', package_then_tamper)
    with pytest.raises(ValueError, match='cook audit hash changed'):
        package.execute({'engine_root': str(engine), 'host_project': str(host), 'destination': str(output)})
