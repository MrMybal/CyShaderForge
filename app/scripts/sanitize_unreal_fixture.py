"""Remove editor file-server credentials from the opt-in packaged test fixture only."""

import argparse
from pathlib import Path
from cyshaderforge.project import write_json, digest


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--receipt', type=Path, required=True)
    args = p.parse_args()
    root = args.root.resolve()
    rows = []
    if not (root / 'Windows/ShaderForgeHost/Binaries/Win64/ShaderForgeHost.exe').is_file():
        raise ValueError('Expected the controlled packaged ShaderForgeHost fixture')
    for file in root.rglob('*.ini'):
        lines = file.read_text(encoding='utf-8-sig').splitlines(True)
        section = ''
        kept = []
        keys = []
        for line in lines:
            if line.lstrip().startswith('['):
                section = line.strip()
            if 'AndroidFileServer' in section and line.split('=', 1)[0].strip() == 'SecurityToken':
                keys.append('SecurityToken')
            else:
                kept.append(line)
        if keys:
            file.write_text(''.join(kept), encoding='utf8', newline='')
            rows.append({'file': file.relative_to(root).as_posix(), 'removed_keys': keys, 'sha256': digest(file)})
    write_json(args.receipt, {'fixture_only': True, 'changed_shader_settings': False, 'files': rows})


if __name__ == '__main__':
    main()
