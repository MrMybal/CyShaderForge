"""Synthetic Android APK/renderer contracts; real qualification is kept separately."""

import json
import subprocess
import zipfile
from pathlib import Path
import pytest
from cyshaderforge import unreal_android as android
from cyshaderforge.unreal_android_scene import verify
from cyshaderforge.project import write_json


def apk_fixture(monkeypatch, tmp_path, *, package='org.cyshaderforge.fixture', embedded=True):
    sdk = tmp_path / 'sdk'
    tool = sdk / 'build-tools/34.0.0/aapt.exe'
    tool.parent.mkdir(parents=True)
    tool.touch()
    monkeypatch.setenv('ANDROID_HOME', str(sdk))
    monkeypatch.setattr(
        subprocess,
        'run',
        lambda *a, **kw: subprocess.CompletedProcess(
            [],
            0,
            f"package: name='{package}'\nlaunchable-activity: name='com.epicgames.unreal.GameActivity'\nnative-code: 'arm64-v8a'\n",
            '',
        ),
    )
    file = tmp_path / 'app.apk'
    with zipfile.ZipFile(file, 'w') as z:
        z.writestr('lib/arm64-v8a/libUnreal.so', b'synthetic')
        if embedded:
            z.writestr('assets/main.obb.png', b'cooked')
    return file


def test_apk_identifies_library_and_rejects_missing_cook(monkeypatch, tmp_path):
    file = apk_fixture(monkeypatch, tmp_path, embedded=False)
    with pytest.raises(ValueError, match='embedded cooked'):
        android.inspect_apk(file)
    with zipfile.ZipFile(file, 'a') as z:
        z.writestr('assets/main.obb.png', b'data')
    value = android.inspect_apk(file)
    assert value['package'] == 'org.cyshaderforge.fixture' and len(value['native_lib_sha256']) == 64


def test_apk_cannot_target_an_unrelated_application(monkeypatch, tmp_path):
    file = apk_fixture(monkeypatch, tmp_path, package='com.example.game')
    with pytest.raises(ValueError, match='Only an org.cyshaderforge'):
        android.inspect_apk(file)


def test_application_log_keeps_own_processes_only(tmp_path):
    class Adb:
        def shell(self, *a, **kw):
            return subprocess.CompletedProcess(
                [],
                0,
                '11-06 10:00:00 111 112 I ActivityManager: Start proc 987:org.cyshaderforge.fixture/u0\n'
                '11-06 10:00:01 987 999 E UE: failure\n'
                '11-06 10:00:01 555 666 E OtherApp: private\n',
                '',
            )

    android.collect_app_log(Adb(), 'org.cyshaderforge.fixture', tmp_path)
    text = (tmp_path / 'application.log').read_text()
    assert 'failure' in text and 'private' not in text
    with pytest.raises(ValueError):
        android.collect_app_log(Adb(), 'com.example', tmp_path)


def test_application_readback_cleanup_is_confined_to_one_user_package_and_trial():
    from cyshaderforge.unreal_android import app_output_directory

    root = '/data/local/tmp/cysf-run-' + 'a' * 32
    assert (
        app_output_directory(root, 'org.cyshaderforge.fixture', '10')
        == '/storage/emulated/10/Android/data/org.cyshaderforge.fixture/files/CyShaderForge/' + 'a' * 32
    )
    for job, package, user in [
        (root + ';id', 'org.cyshaderforge.fixture', '0'),
        (root, 'com.game', '0'),
        (root, 'org.cyshaderforge.fixture', '../0'),
    ]:
        with pytest.raises(ValueError):
            app_output_directory(job, package, user)


def scene_fixture(root):
    outputs = []
    for phase in ('reference', 'repeat'):
        for view in range(3):
            name = f'{phase}-{view}.bgra8'
            (root / name).write_bytes(bytes([20 + view, 30, 40, 255, 100, 90, 80, 255]) * 32)
            outputs.append(
                dict(phase=phase, view=view, width=8, height=8, file=name, saved=True, samples_us=[100.0] * 7)
            )
    value = dict(
        schemaVersion=1,
        workload_id='unreal_android_scene_v1',
        real_rhi=True,
        backend='Vulkan',
        requires_cooked_data=True,
        gpu='Synthetic',
        driver_version='Test',
        engine_version='5.5.4-test',
        outputs=outputs,
        actors=[{'actor': 'mesh'}],
        residents=[{'output_hash': 'a' * 40}],
        xr_active=True,
        passed=True,
    )
    write_json(root / 'scene-readbacks.json', value)
    return value


def test_scene_checks_real_pixels_and_repetitions(tmp_path):
    scene_fixture(tmp_path)
    result = verify(tmp_path, require_xr=True)
    assert result['passed'] and result['stable'] and result['nonblank'] and result['gain_claim'] is None
    file = tmp_path / 'repeat-2.bgra8'
    data = bytearray(file.read_bytes())
    data[0] += 3
    file.write_bytes(data)
    result = verify(tmp_path)
    assert not result['passed'] and result['cases'][2]['failed_channels'] == 1


def test_scene_rejects_blank_images_and_false_native_success(tmp_path):
    value = scene_fixture(tmp_path)
    for row in value['outputs']:
        (tmp_path / row['file']).write_bytes(bytes(8 * 8 * 4))
    assert not verify(tmp_path)['passed']
    value['xr_active'] = False
    write_json(tmp_path / 'scene-readbacks.json', value)
    with pytest.raises(ValueError, match='summary'):
        verify(tmp_path, require_xr=True)


@pytest.mark.parametrize('mutation', ['samples', 'path', 'extent', 'repeat'])
def test_scene_refuses_malformed_evidence(tmp_path, mutation):
    value = scene_fixture(tmp_path)
    row = value['outputs'][0]
    if mutation == 'samples':
        row['samples_us'][0] = float('nan')
    if mutation == 'path':
        row['file'] = '../escape'
    if mutation == 'extent':
        row['width'] = 0
    if mutation == 'repeat':
        value['outputs'][1]['view'] = 0
    (tmp_path / 'scene-readbacks.json').write_text(json.dumps(value), encoding='utf8')
    with pytest.raises(ValueError):
        verify(tmp_path)


def test_packaging_arguments_are_literal_powershell_values():
    from cyshaderforge.unreal_android_package import ps_literal

    assert ps_literal("D:/a' b/$(value)`file") == "'D:/a'' b/$(value)`file'"
    with pytest.raises(ValueError):
        ps_literal('path\ncommand')


@pytest.mark.parametrize('wrong', [False, True])
def test_android_variant_history_retains_oracle_rejection_and_export(monkeypatch, tmp_path, wrong):
    from cyshaderforge import unreal, unreal_android_validation as validation
    from cyshaderforge.unreal_runtime import verify as verify_runtime
    from test_unreal import capture, Compiler
    from test_runtime import Context
    from test_unreal_runtime import receipt
    from cyshaderforge.project import digest
    from cyshaderforge.history import History
    import shutil

    cap = capture(tmp_path, 'global', 'compute')
    value = unreal.load_capture(cap)
    value['selection'].update(shader_type='FCysfRuntimeProbeCS', shader_format='SF_VULKAN_ES31_ANDROID', entry='MainCS')
    write_json(cap / 'capture.json', value)
    ctx = Context(tmp_path / 'job')
    root = Path(unreal.create(ctx, cap)['experiment'])

    class Compile(Compiler):
        def run(self, context, p):
            r = super().run(context, p)
            r['compilation'].update(output_hash='a' * 40, engine_version=value['engine_version'])
            return r

    variant = unreal.propose(ctx, root, 'equivalent', Compile(), 'engine', 'host')['variant']

    def identity(p):
        return {
            'package': 'org.cyshaderforge.fixture',
            'activity': 'Activity',
            'native_lib_sha256': 'b' * 64,
            'apk_sha256': ('c' if Path(p).name == 'candidate.apk' else 'd') * 64,
            'bytes': 64,
        }

    monkeypatch.setattr(validation, 'inspect_apk', identity)

    class Worker:
        def run(self, context, p):
            dest = Path(p['destination'])
            rb = dest / 'readbacks'
            rb.mkdir(parents=True)
            r = receipt(rb)
            r.update(backend='Vulkan', engine_version=value['engine_version'], output_hash=p['expected_output_hash'])
            if wrong and Path(p['apk']).name == 'candidate.apk':
                case = next(c for c in r['cases'] if c['count'] == 65)
                case['passed'] = False
                r['passed'] = False
                f = rb / case['file']
                b = bytearray(f.read_bytes())
                b[0] ^= 1
                f.write_bytes(b)
            write_json(rb / 'runtime.json', r)
            checked = verify_runtime(rb)
            checked.update(android={'firmware': 'synthetic'}, apk=identity(p['apk']))
            write_json(dest / 'android-proof.json', checked)
            return {'ok': True, 'result': checked}

    result = validation.validate(ctx, root, variant, 'original.apk', 'candidate.apk', Worker())
    assert result['passed'] == (not wrong)
    assert result['validation']['state'] == ('rejected_outputs' if wrong else 'passed')
    from cyshaderforge.memory import TransformationMemory

    memory = TransformationMemory(tmp_path / 'memory')
    entry = memory.record(root, variant)
    assert entry['outcome'] == ('rejected_host_validation' if wrong else 'validated_only')
    assert entry['pattern']['statistics']['wins'] == 0
    assert not memory.record(root, variant)['recorded']
    unreal.export(root, tmp_path / 'export')
    shutil.rmtree(root)
    exported = tmp_path / 'export/experiment'
    r = unreal.report(exported)
    record = r['variants'][-1]['result']['android_validations'][-1]
    path = exported / record['directory'] / 'readbacks/65.bin'
    path.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='evidence changed'):
        unreal.report(exported)
