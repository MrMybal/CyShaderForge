"""Collect installed dependency notices without copying runtimes or secrets."""

from importlib import metadata
from pathlib import Path
import json
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
out = ROOT / 'LICENCES'
out.mkdir(exist_ok=True)
for source, name in [
    (ROOT / 'LICENSE', 'CyShaderForge.txt'),
    (ROOT / 'external/CyUI/LICENSE', 'CyUI.txt'),
    (ROOT / 'external/CyUI/python/cyui_modules/fonts/OFL.txt', 'CyUI-JetBrains-Mono-OFL.txt'),
    (ROOT / 'external/json/LICENSE.MIT', 'nlohmann-json.txt'),
]:
    shutil.copyfile(source, out / name)
sdk_notices = ROOT / 'runtime/build/cymcp-notices'
if sdk_notices.is_dir():
    shutil.copytree(sdk_notices, out / 'CyMCPSDK', dirs_exist_ok=True)
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
for directory, target in [
    ('external/Vulkan-Headers', 'Vulkan-Headers'),
    ('external/SPIRV-Reflect', 'SPIRV-Reflect'),
    ('runtime/dxc-spirv-1.9.2609', 'DXC-SPIRV'),
]:
    source = ROOT / directory
    if source.exists():
        for file in source.rglob('*'):
            if (
                file.is_file()
                and '.git' not in file.parts
                and (file.name.lower().startswith(('license', 'notice')) or 'LICENSES' in file.parts)
            ):
                dest = out / target / file.relative_to(source)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, dest)
if python_license.exists():
    shutil.copyfile(python_license, out / 'Python.txt')
inventory = []
for dist in sorted(metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
    name = dist.metadata['Name']
    if name.lower() in ('cyshaderforge', 'cyui'):
        continue
    item = {
        'name': name,
        'version': dist.version,
        'license': dist.metadata.get('License-Expression') or dist.metadata.get('License', 'Unknown'),
        'home': dist.metadata.get('Home-page'),
        'project_urls': dist.metadata.get_all('Project-URL') or [],
        'notices': [],
    }
    for relative in dist.files or []:
        text = str(relative).replace('\\', '/')
        if '.dist-info/' in text and (
            '/licenses/' in text.lower() or Path(text).name.lower().startswith(('license', 'copying', 'notice'))
        ):
            source = Path(dist.locate_file(relative))
            if source.is_file():
                target = out / 'python' / name / Path(text).name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                item['notices'].append(str(target.relative_to(out)))
    inventory.append(item)
(out / 'python-packages.json').write_text(json.dumps(inventory, indent=2, ensure_ascii=False), encoding='utf-8')
