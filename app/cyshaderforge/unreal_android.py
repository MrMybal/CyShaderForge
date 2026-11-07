"""Packaged Unreal Android harness over ADB; no Unreal Python bindings."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time
import zipfile
import tempfile
from cytools_core import CyToolError
from .android_transport import Adb, RUN
from .project import ROOT, confined, digest, write_json

PACKAGE = re.compile(r'org\.cyshaderforge\.[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*')


def app_output_directory(root, package, user):
    if not RUN.fullmatch(root) or not PACKAGE.fullmatch(package) or not re.fullmatch(r'[0-9]+', str(user)):
        raise ValueError('Invalid owned Android application output context')
    return (
        '/storage/emulated/' + str(user) + '/Android/data/' + package + '/files/CyShaderForge/' + root.rsplit('-', 1)[1]
    )


def inspect_apk(file):
    file = Path(file).resolve()
    if file.suffix.lower() != '.apk' or not file.is_file():
        raise ValueError('A standalone Development APK is required')
    sdk = (
        os.getenv('ANDROID_HOME')
        or os.getenv('ANDROID_SDK_ROOT')
        or str(Path(os.getenv('LOCALAPPDATA', '')) / 'Android/Sdk')
    )
    tools = sorted(
        (Path(sdk) / 'build-tools').glob('*/aapt.exe'),
        key=lambda p: tuple(int(v) for v in p.parent.name.split('.') if v.isdigit()),
        reverse=True,
    )
    if not tools:
        raise CyToolError('MissingDependency', 'Android SDK build-tools aapt is required')
    with tempfile.TemporaryDirectory(prefix='cysf-apk-') as temporary:
        selected = file
        if os.name == 'nt' and len(str(file)) >= 240:
            import shutil

            selected = Path(temporary) / 'input.apk'
            shutil.copyfile(file, selected)
        result = subprocess.run(
            [str(tools[0]), 'dump', 'badging', str(selected)],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    package = re.search(r"^package: name='([^']+)'", result.stdout, re.M)
    activity = re.search(r"^launchable-activity: name='([^']+)'", result.stdout, re.M)
    if result.returncode or not package or not PACKAGE.fullmatch(package[1]):
        raise ValueError('Only an org.cyshaderforge.* qualification APK may be installed by this operation')
    if not activity or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.]+', activity[1]):
        raise ValueError('APK has no unambiguous launch activity')
    if "'arm64-v8a'" not in result.stdout:
        raise ValueError('APK must include arm64-v8a')
    with zipfile.ZipFile(file) as archive:
        if 'assets/main.obb.png' not in archive.namelist() or archive.getinfo('assets/main.obb.png').file_size == 0:
            raise ValueError(
                'APK is missing its embedded cooked data; enable bPackageDataInsideApk and use Unreal default staging'
            )
        entry = archive.getinfo('lib/arm64-v8a/libUnreal.so')
        if entry.file_size > 2 * 1024**3:
            raise ValueError('Native APK library exceeds the qualification limit')
        with archive.open(entry) as stream:
            native = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {
        'package': package[1],
        'activity': activity[1],
        'apk_sha256': digest(file),
        'native_lib_sha256': native,
        'bytes': file.stat().st_size,
    }


def stop_owned_app(adb, root, package):
    if not RUN.fullmatch(root) or not PACKAGE.fullmatch(package):
        raise ValueError('Invalid owned Android application context')
    script = f'pid=$(cat {root}/app.pid 2>/dev/null); case "$pid" in ""|*[!0-9]*) exit 0;; esac; '
    script += f'case "$(tr \'\\000\' \' \' < /proc/$pid/cmdline 2>/dev/null)" in {package}\\ *) am force-stop {package};; esac'
    adb.shell(script, timeout=5, check=False)


def collect_app_log(adb, package, destination):
    """Keep only messages belonging to the qualification package/processes."""
    if not PACKAGE.fullmatch(package):
        raise ValueError('Invalid qualification package')
    log = adb.shell('logcat -d -t 15000', timeout=10, check=False).stdout
    pids = set(re.findall(r'Start proc (\d+):' + re.escape(package), log))
    lines = []
    for line in log.splitlines():
        columns = line.split()
        if package in line or (len(columns) > 3 and columns[2] in pids):
            lines.append(line)
    (Path(destination) / 'application.log').write_text('\n'.join(lines)[-131072:], encoding='utf8')


def execute(request):
    settings = request['_android']
    adb = Adb(settings['device'], settings['adb'])
    root = settings['root']
    if not RUN.fullmatch(root):
        raise ValueError('Invalid Android trial directory')
    apk = Path(request['apk']).resolve()
    identity = inspect_apk(apk)
    package = identity['package']
    mode = request.get('mode', 'compute')
    if mode not in ('compute', 'scene', 'buffer', 'texture'):
        raise ValueError('Unknown Android harness workload')
    plan = request.get('scene_plan')
    if plan is not None:
        from .unreal_android_scene_plan import validate

        validate(plan)
        if mode != 'scene':
            raise ValueError('A camera plan requires the scene workload')
    compute_plan = request.get('compute_plan')
    if mode in ('buffer', 'texture'):
        if mode == 'buffer':
            from .unreal_compute_plan import validate as validate_compute
        else:
            from .unreal_texture_plan import validate as validate_compute
        if compute_plan is None:
            raise ValueError('Declared compute workload requires a compute plan')
        validate_compute(compute_plan)
    elif compute_plan is not None:
        raise ValueError('A compute plan requires a declared compute workload')
    if request.get('xr', False) and mode != 'scene':
        raise ValueError('XR qualification requires the scene workload')
    scene_map = request.get('map', '/Game/CysfScene/Scene')
    if not re.fullmatch(r'/(Game|Engine|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+', scene_map):
        raise ValueError('Invalid Unreal scene map package')
    destination = Path(request['destination']).resolve()
    if destination.exists():
        raise ValueError('Choose a new Android proof destination')
    destination.mkdir(parents=True)
    if not request.get('_app_lease'):
        raise ValueError('Use the isolated Android Unreal worker')
    report_name = {
        'compute': 'runtime.json',
        'scene': 'scene-readbacks.json',
        'buffer': 'buffer-readbacks.json',
        'texture': 'texture-readbacks.json',
    }[mode]
    current_user = adb.shell('am get-current-user').stdout.strip()
    if not current_user.isdigit():
        raise ValueError('Android foreground user is unavailable')
    if request.get('_app_user', current_user) != current_user:
        raise ValueError('Android foreground user changed before the trial')
    remote = app_output_directory(root, package, current_user)
    started = time.monotonic()
    try:
        if adb.shell('pidof ' + package, check=False).stdout.strip():
            raise CyToolError('Busy', 'The qualification application is already running')
        adb.shell('mkdir -p ' + root + ' && printf %s ' + package + ' > ' + root + '/owned.package')
        apk_path = (
            adb.shell('pm path --user ' + current_user + ' ' + package, check=False)
            .stdout.strip()
            .removeprefix('package:')
        )
        existing = (
            adb.shell('sha256sum ' + shlex.quote(apk_path), check=False).stdout.split()
            if re.fullmatch(r'/data/app/[A-Za-z0-9_./~+=-]+/base\.apk', apk_path)
            else []
        )
        installed = not existing or existing[0] != identity['apk_sha256']
        if installed:
            adb.command(['install', '-r', '-t', '--user', current_user, str(apk)], timeout=180)
        apk_path = adb.shell('pm path --user ' + current_user + ' ' + package).stdout.strip().removeprefix('package:')
        if not re.fullmatch(r'/data/app/[A-Za-z0-9_./~+=-]+/base\.apk', apk_path):
            raise ValueError('Unexpected installed APK path')
        actual = adb.shell('sha256sum ' + shlex.quote(apk_path)).stdout.split()
        if not actual or actual[0] != identity['apk_sha256']:
            raise ValueError('Installed APK differs from the selected package')
        adb.shell('mkdir -p ' + root)
        before = adb.telemetry()
        device = adb.identity()
        # Wake the display for our activity's window creation. This does not
        # bypass the headset sensor or manufacture VR focus for XR validation.
        adb.shell('input keyevent KEYCODE_WAKEUP', timeout=5, check=False)
        option = {
            'compute': 'CysfRuntimeReport',
            'scene': 'CysfQuestSceneReport',
            'buffer': 'CysfBufferReport',
            'texture': 'CysfTextureReport',
        }[mode]
        args = (
            '-' + option + '=' + remote + ' -vulkan -DeviceProfile=CyShaderForgeQuest -unattended -nosplash -nullsound'
        )
        args += ' -vr -CysfRequireXR' if request.get('xr', False) else ' -nohmd'
        if mode == 'scene':
            args = scene_map + ' -CysfQuestSceneMap=' + scene_map + ' ' + args
        if plan is not None:
            file = destination / 'scene-plan.json'
            write_json(file, plan)
            adb.shell('mkdir -p ' + remote)
            adb.command(['push', str(file), remote + '/scene-plan.json'])
            actual = adb.shell('sha256sum ' + remote + '/scene-plan.json').stdout.split()
            if not actual or actual[0] != digest(file):
                raise ValueError('Transferred camera plan differs from the request')
            args += ' -CysfQuestScenePlan=' + remote + '/scene-plan.json'
        if compute_plan is not None:
            file = destination / 'compute-plan.json'
            write_json(file, compute_plan)
            adb.shell('mkdir -p ' + remote)
            adb.command(['push', str(file), remote + '/compute-plan.json'])
            actual = adb.shell('sha256sum ' + remote + '/compute-plan.json').stdout.split()
            if not actual or actual[0] != digest(file):
                raise ValueError('Transferred compute plan differs from the request')
            args += ' -CysfComputePlan=' + remote + '/compute-plan.json'
        if request.get('_shader_override'):
            if mode not in ('scene', 'buffer', 'texture'):
                raise ValueError('Runtime substitution requires a registered scene or declared compute workload')
            override = request['_shader_override']
            artifact = Path(override['artifact']).resolve()
            if (
                not artifact.is_file()
                or not 0 < artifact.stat().st_size <= 64 * 1024**2
                or digest(artifact) != override['artifact_sha256']
            ):
                raise ValueError('Compiled runtime override artifact changed')
            # Only the validated internal workflow can introduce native code.
            manifest = {
                k: override[k]
                for k in (
                    'schemaVersion',
                    'engine_version',
                    'context_id',
                    'original_output_hash',
                    'output_hash',
                    'stage',
                    'artifact_sha256',
                )
            }
            write_json(destination / 'runtime-override.json', manifest)
            adb.shell('mkdir -p ' + remote)
            adb.command(['push', str(artifact), remote + '/candidate.uebin'], timeout=30)
            adb.command(['push', str(destination / 'runtime-override.json'), remote + '/runtime-override.json'])
            actual = adb.shell('sha256sum ' + remote + '/candidate.uebin').stdout.split()
            if not actual or actual[0] != override['artifact_sha256']:
                raise ValueError('Transferred native shader differs from the compiled artifact')
            args += ' -CysfRuntimeShaderOverride=' + remote + '/runtime-override.json'
        deadline = max(5, int(settings['timeout'] - (time.monotonic() - started)))
        body = f"""echo $$ > {root}/run.pid
cleanup() {{ pid=$(cat {root}/app.pid 2>/dev/null); case "$pid" in ""|*[!0-9]*) return;; esac; case "$(tr '\\000' ' ' < /proc/$pid/cmdline 2>/dev/null)" in {package}\\ *) am force-stop {package};; esac; }}
trap cleanup EXIT HUP INT TERM
am start -W -n {package}/{identity['activity']} --es cmdline {shlex.quote(args)} > {root}/launch.txt 2>&1
launch=$(cat {root}/launch.txt)
printf '%s\n' "$launch"
case "$launch" in *LaunchCheckControllerRequiredDialogActivity*) exit 42;; *Error:*) exit 43;; esac
missing=0; checks=0
while [ ! -f {remote}/{report_name} ]; do
pids=$(pidof {package}); pid=${{pids%% *}}; case "$pid" in ""|*[!0-9]*) missing=$((missing+1));; *) missing=0; echo "$pid" > {root}/app.pid;; esac
[ "$missing" -ge 10 ] && exit 44
checks=$((checks+1))
if [ "$checks" -ge 10 ]; then
checks=0; power=$(dumpsys power); case "$power" in *mWakefulness=Asleep*) exit 45;; esac
fi
sleep 1
done
"""
        value = adb.shell(
            'timeout -s TERM ' + str(deadline) + ' sh -c ' + shlex.quote(body), timeout=deadline + 5, check=False
        )
        (destination / 'launch.log').write_text(value.stdout + value.stderr, encoding='utf8')
        if value.returncode == 42:
            raise CyToolError(
                'InputRequired',
                'Quest requests controllers; use the hands-compatible qualification APK or activate the controllers',
            )
        if value.returncode == 44:
            raise CyToolError(
                'DeviceError', 'Qualification app stopped or could not start; inspect application.log and launch.log'
            )
        if value.returncode == 45:
            raise CyToolError(
                'InputRequired',
                'The headset/display went to sleep before the receipt; keep it awake and retry the retained experiment',
            )
        if value.returncode:
            raise CyToolError(
                'Timeout' if value.returncode in (124, 137, 143) else 'DeviceError',
                'Unreal Android harness did not produce its receipt before the deadline; inspect launch.log',
            )
        local = destination / 'readbacks'
        local.mkdir()
        adb.command(['pull', remote + '/' + report_name, str(local / report_name)])
        receipt = json.loads((local / report_name).read_text(encoding='utf-8-sig'))
        rows = receipt.get('cases', []) if mode in ('compute', 'buffer', 'texture') else receipt.get('outputs', [])
        if not 1 <= len(rows) <= 64:
            raise ValueError('Unexpected Android readback count')
        for row in rows:
            name = row['file']
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', name) or name in ('.', '..'):
                raise ValueError('Unsafe Android readback file')
            size = adb.shell('stat -c %s ' + remote + '/' + name).stdout.strip()
            if not size.isdigit() or int(size) > 32 * 1024**2:
                raise ValueError('Android readback exceeds size limit')
            adb.command(['pull', remote + '/' + name, str(confined(local, name))], timeout=30)
        if mode == 'compute':
            from .unreal_runtime import verify

            checked = verify(local, require_cooked=True, expected_output_hash=request.get('expected_output_hash', ''))
        elif mode == 'buffer':
            from .unreal_buffer_readbacks import verify

            checked = verify(
                local, expected_plan=compute_plan, expected_output_hash=request.get('expected_output_hash', '')
            )
        elif mode == 'texture':
            from .unreal_texture_readbacks import verify

            checked = verify(
                local, expected_plan=compute_plan, expected_output_hash=request.get('expected_output_hash', '')
            )
        else:
            from .unreal_android_scene import verify

            checked = verify(local, require_xr=request.get('xr', False), expected_plan=plan)
        if checked['backend'] != 'Vulkan':
            raise ValueError('Android selected a different RHI')
        checked.update(
            android=device,
            apk=identity,
            execution_conditions={'before': before, 'after': adb.telemetry()},
            transport_wall_ms=(time.monotonic() - started) * 1000,
            apk_install_performed=installed,
            mode=mode,
        )
        write_json(destination / 'android-proof.json', checked)
        return {'ok': True, 'directory': str(destination), 'result': checked, 'log': str(destination / 'launch.log')}
    finally:
        try:
            collect_app_log(adb, package, destination)
        except CyToolError:
            pass
        if (destination / 'android-proof.json').is_file():
            write_json(
                destination / 'checksums.json',
                {
                    p.relative_to(destination).as_posix(): digest(p)
                    for p in destination.rglob('*')
                    if p.is_file() and p.name != 'checksums.json'
                },
            )
        try:
            stop_owned_app(adb, root, package)
        except CyToolError:
            pass
        try:
            adb.cleanup(root)
        except CyToolError:
            pass
        # Only this UUID's application output directory may be removed.
        if re.fullmatch(
            r'/storage/emulated/[0-9]+/Android/data/org\.cyshaderforge\.[A-Za-z0-9_.]+/files/CyShaderForge/[a-f0-9]{32}',
            remote,
        ):
            try:
                adb.shell('rm -rf -- ' + remote, timeout=5, check=False)
            except CyToolError:
                pass
