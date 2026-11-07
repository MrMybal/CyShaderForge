"""Sequential native correctness qualification; no concurrent GPU workloads or timings."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from cyshaderforge.project import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    root = args.destination.resolve()
    if root.exists():
        raise ValueError('Use a new matrix directory')
    root.mkdir(parents=True)
    for name, adapter in [('nvidia', 0), ('amd', 1)]:
        for kind in ('vertex', 'pixel', 'material'):
            print(f'Qualifying {kind} / {name} (requested adapter {adapter})', flush=True)
            command = [
                sys.executable,
                str(ROOT / 'app/scripts/qualify_unreal_raster.py'),
                '--kind',
                kind,
                '--adapter',
                str(adapter),
                '--destination',
                str(root / f'{kind}-{name}'),
                '--worker-timeout',
                '180',
            ]
            subprocess.run(command, check=True)
            result = json.loads((root / f'{kind}-{name}' / 'qualification.json').read_text())
            assert result['hardware']['vendor_id'] == (4318 if name == 'nvidia' else 4098), result['hardware']


if __name__ == '__main__':
    main()
