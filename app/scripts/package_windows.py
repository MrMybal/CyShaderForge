"""Assemble a relocatable Windows payload and optionally build a CyInstaller release."""

import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
IGNORED = shutil.ignore_patterns('__pycache__', '*.pyc', '*.egg-info')
ARCHIVED_PACKAGES = {
    'anyio', 'click', 'httpcore', 'httpx', 'idna', 'jsonschema', 'jsonschema-specifications',
    'packaging', 'pydantic', 'pygments', 'referencing', 'starlette', 'uvicorn',
}
CRT_FILES = ('msvcp140.dll', 'msvcp140_atomic_wait.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def find_crt():
    vcvars = os.environ.get('VCToolsRedistDir')
    if vcvars:
        crt = Path(vcvars) / 'x64/Microsoft.VC143.CRT'
        if all((crt / name).is_file() for name in CRT_FILES):
            return crt
    tools = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)'))
    vswhere = tools / 'Microsoft Visual Studio/Installer/vswhere.exe'
    if vswhere.is_file():
        install = subprocess.check_output([
            str(vswhere), '-latest', '-products', '*', '-requires',
            'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-property', 'installationPath',
        ], text=True).strip()
        if install:
            choices = (Path(install) / 'VC/Redist/MSVC').glob('*/x64/Microsoft.VC143.CRT')
            usable = [path for path in choices if path.parents[1].name.replace('.', '').isdigit()
                      and all((path / name).is_file() for name in CRT_FILES)]
            if usable:
                return max(usable, key=lambda path: tuple(map(int, path.parents[1].name.split('.'))))
    raise FileNotFoundError('Find the Visual C++ x64 redistributable DLLs and pass --crt-dir')


def stage_python(output, crt):
    base = Path(sys.base_prefix)
    version = f'python{sys.version_info.major}{sys.version_info.minor}'
    for name in ('python.exe', 'pythonw.exe', 'python3.dll', f'{version}.dll'):
        copy(base / name, output / name)
    for name in CRT_FILES:
        copy(crt / name, output / name)
    shutil.copytree(
        base / 'DLLs', output / 'DLLs',
        ignore=shutil.ignore_patterns('_tkinter.pyd', 'tcl*.dll', 'tk*.dll', '*.pdb'),
    )
    # Like the Windows embeddable runtime, load the standard library from a single archive.
    stdlib = base / 'Lib'
    with ZipFile(output / f'{version}.zip', 'w') as archive:
        for directory, dirs, files in os.walk(stdlib):
            dirs[:] = sorted(set(dirs) - {'site-packages', 'test', 'tests', '__pycache__'})
            for name in sorted(files):
                path = Path(directory) / name
                if path.suffix not in {'.pyc', '.pdb'}:
                    archive.write(path, path.relative_to(stdlib).as_posix())
    packages = output / 'Lib/site-packages'
    packages.mkdir(parents=True)
    with ZipFile(output / 'packages.zip', 'w') as archive:
        for line in (ROOT / 'app/requirements.lock.txt').read_text().splitlines():
            name, pinned = line.split('==')
            if name in {'pytest', 'iniconfig', 'pluggy'}:
                continue
            dist = metadata.distribution(name)
            if dist.version != pinned:
                raise ValueError(f'{name} must be installed at {pinned}, found {dist.version}')
            site = Path(dist.locate_file('.')).resolve()
            for record in dist.files or ():
                source = Path(dist.locate_file(record)).resolve()
                if not source.is_relative_to(site) or not source.is_file():
                    continue
                relative = source.relative_to(site)
                if {'test', 'tests', '__pycache__'}.intersection(relative.parts) or source.suffix in {'.pyc', '.pyi'}:
                    continue
                if name.lower() in ARCHIVED_PACKAGES and source.suffix not in {'.pyd', '.dll', '.pth'}:
                    archive.write(source, relative.as_posix())
                else:
                    copy(source, packages / relative)
    (output / f'{version}._pth').write_text(
        f'.\n{version}.zip\nDLLs\npackages.zip\nLib/site-packages\n../../app\n../../external/CyUI/python\nimport site\n',
        encoding='ascii',
    )
    (packages / 'cysf-runtime.pth').write_text('import sys; sys.dont_write_bytecode = True\n', encoding='ascii')


def stage(output, native, crt):
    output.mkdir(parents=True, exist_ok=False)
    for name in ('README.md', 'README.fr.md', 'CHANGELOG.md', 'LICENSE', 'pyproject.toml',
                 'app/desktop.py', 'app/cysf.py', 'app/tool.py',
                 'app/dependencies.lock.json', 'app/requirements.lock.txt',
                 'app/mcp.example.json', 'app/documentation.example.json'):
        copy(ROOT / name, output / name)
    for name in ('app/cyshaderforge', 'app/demo', 'app/docs', 'Documentation', 'LICENCES', 'external/CyUI/python'):
        shutil.copytree(ROOT / name, output / name, ignore=IGNORED)
    if (ROOT / 'external/CyUI/locales').is_dir():
        shutil.copytree(ROOT / 'external/CyUI/locales', output / 'external/CyUI/locales', ignore=IGNORED)
    tracked = subprocess.check_output(
        ['git', '-c', f'safe.directory={ROOT.as_posix()}', 'ls-files', '-z', '--', 'app/scripts', 'examples', 'integrations/unreal'],
        cwd=ROOT,
    ).decode('utf-8').split('\0')
    for name in filter(None, tracked):
        copy(ROOT / name, output / name)
    (output / 'app/.cyinstaller-managed').touch()
    native_output = output / 'runtime/build/Release'
    for name in ('cysf-cymcp.dll', 'cysf-worker.exe', 'cysf-vulkan-worker.exe', 'cysf-spirv-inspect.exe'):
        copy(native / name, native_output / name)
    # Instrumented builds share the application's one CyInsight runtime.
    if (native / 'CyInsightLib.dll').is_file():
        copy(native / 'CyInsightLib.dll', native_output / 'CyInsightLib.dll')
    notices = native.parent / 'cymcp-notices'
    if notices.is_dir():
        shutil.copytree(notices, output / 'LICENCES/CyMCPSDK', dirs_exist_ok=True)
    copy(native / 'CyShaderForge.exe', output / 'CyShaderForge.exe')
    dxc = 'runtime/dxc-spirv-1.9.2609/bin/x64'
    for name in ('dxc.exe', 'dxcompiler.dll', 'dxil.dll'):
        copy(ROOT / dxc / name, output / dxc / name)
    android = 'runtime/android-arm64/cysf-vulkan-worker'
    if (ROOT / android).is_file():
        copy(ROOT / android, output / android)
    stage_python(output / 'runtime/python', crt)


def validate_product(manifest):
    """Keep installer labels and fresh-install destinations tied to the product."""
    if manifest['app']['id'] != 'mrmybal.cyshaderforge' or manifest['app']['name'] != 'CyShaderForge':
        raise ValueError('Preserve the CyShaderForge product name and permanent app ID')
    install = manifest['install']
    if install.get('allow_custom_dir') is not True:
        raise ValueError('Users must be able to choose their installation directory')
    for directory in install.get('default_dir', {}).values():
        if directory.replace('\\', '/').rstrip('/').split('/')[-1] not in {'CyShaderForge', '{app.name}'}:
            raise ValueError('The default installation folder must use the real product name')
    for shortcut in manifest.get('integration', {}).get('shortcuts', []):
        if shortcut['name'] != 'CyShaderForge':
            raise ValueError('Application shortcuts must use the real product name')


def restage_release(output, previous, version, manifest):
    """Reuse a verified same-version payload; refresh only documentation and this script."""
    previous = previous.resolve(strict=True)
    update = json.loads((previous / 'update.json').read_text(encoding='utf-8'))
    if update['app_id'] != manifest['app']['id'] or update['version'] != version:
        raise ValueError('Repackaging requires the same application ID and application version')
    if update['signing'] != manifest['signing']:
        raise ValueError('Repackaging must preserve the existing release trust policy')
    payload = update['assets']['win-x64']['payload']
    archive_path = (previous / payload['file']).resolve(strict=True)
    if not archive_path.is_relative_to(previous):
        raise ValueError('Payload must remain inside the previous release directory')
    if archive_path.stat().st_size != payload['size'] or hashlib.sha256(archive_path.read_bytes()).hexdigest() != payload['sha256']:
        raise ValueError('Previous payload checksum mismatch')
    with ZipFile(archive_path) as archive:
        packaged = tomllib.loads(archive.read('pyproject.toml').decode('utf-8'))
        if packaged['project']['version'] != version:
            raise ValueError('Packaged application version does not match the release')
        for item in archive.infolist():
            target = (output / item.filename).resolve()
            if not target.is_relative_to(output) or '\\' in item.filename or ':' in item.filename or (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f'Unsafe payload member: {item.filename}')
        output.mkdir(parents=True, exist_ok=False)
        archive.extractall(output)
    for name in ('README.md', 'README.fr.md', 'CHANGELOG.md', 'app/scripts/package_windows.py'):
        copy(ROOT / name, output / name)
    for name in ('app/docs', 'Documentation'):
        shutil.copytree(ROOT / name, output / name, dirs_exist_ok=True, ignore=IGNORED)


def release(args, version):
    engine = args.engine.resolve(strict=True)
    engine_dir = engine.parent
    lock = json.loads((ROOT / '.cyinstaller/engine.lock.json').read_text(encoding='utf-8'))
    for name, expected in lock['files'].items():
        path = engine_dir / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'CyInstaller tool checksum mismatch: {name}')
    configured = json.loads((ROOT / '.cyinstaller/cyinstaller.json').read_text(encoding='utf-8'))
    validate_product(configured)
    if configured['signing'] != {'mode': 'github'}:
        raise ValueError('This distribution requires explicit GitHub verification without a signing key')
    command = [
        str(engine), 'release', '--changelog', str(ROOT / 'CHANGELOG.md'),
        '--app-dir', str(args.stage.resolve()), '--version', version, '--platform', 'win-x64',
        '--out', str(args.out.resolve()),
    ]
    if args.previous:
        command += ['--previous', str(args.previous.resolve(strict=True))]
    if args.offline_only:
        command.append('--no-websetup')
    with TemporaryDirectory(prefix='cysf-release-') as directory:
        manifest = Path(directory) / 'cyinstaller.json'
        copy(ROOT / '.cyinstaller/cyinstaller.json', manifest)
        copy(ROOT / 'LICENSE', manifest.with_name('LICENSE'))
        # This release never obtains a key implicitly from the publisher's environment.
        environment = {key: value for key, value in os.environ.items()
                       if key not in {'CYINSTALLER_SIGNING_KEY', 'CYINSTALLER_ROTATE_FROM_KEY'}}
        subprocess.run([str(engine), 'manifest', 'validate', str(manifest)], check=True, env=environment)
        subprocess.run([*command, '--manifest', str(manifest)], check=True, env=environment)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True, help='A new folder to assemble')
    parser.add_argument('--reuse-release', type=Path, help='Verified same-version release to reuse without rebuilding binaries or Python')
    parser.add_argument('--native', type=Path, default=ROOT / 'runtime/build/Release')
    parser.add_argument('--crt-dir', type=Path, help='Visual C++ x64 CRT directory when Visual Studio is not detected')
    parser.add_argument('--engine', type=Path, help='SHA256-pinned official CyInstaller CLI for this GitHub-mode release')
    parser.add_argument('--out', type=Path, help='Output folder for release files')
    parser.add_argument('--previous', type=Path, help='Previous release update.json')
    parser.add_argument('--offline-only', action='store_true')
    args = parser.parse_args()
    if bool(args.engine) != bool(args.out):
        parser.error('--engine and --out are required together')
    if args.out and args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error('--out must name an empty or new release directory')
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    version = project['project']['version']
    manifest = json.loads((ROOT / '.cyinstaller/cyinstaller.json').read_text(encoding='utf-8'))
    validate_product(manifest)
    if args.reuse_release:
        restage_release(args.stage.resolve(), args.reuse_release, version, manifest)
    else:
        stage(args.stage.resolve(), args.native.resolve(), args.crt_dir or find_crt())
    print(f"Assembled {manifest['app']['name']} {version} at {args.stage.resolve()}", flush=True)
    if args.engine:
        release(args, version)


if __name__ == '__main__':
    main()
