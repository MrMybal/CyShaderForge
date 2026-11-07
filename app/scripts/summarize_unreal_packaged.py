"""Join audited cook identity and independently recomputed cooked game readbacks."""

import argparse
import json
from pathlib import Path
from cyshaderforge.project import digest, write_json
from cyshaderforge.unreal_runtime import verify


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--adapters', type=int, nargs='+', required=True)
    a = p.parse_args()
    root = a.root.resolve()
    qualification = json.loads((root / 'qualification.json').read_text())
    rows = []
    for adapter in a.adapters:
        folder = root / f'runtime-adapter-{adapter}'
        result = verify(folder / 'readbacks', expected_output_hash=qualification['output_hash'])
        saved = json.loads((folder / 'runtime-proof.json').read_text())
        if (
            not result['passed']
            or result['engine_version'] != qualification['engine_version']
            or saved['requested_adapter'] != adapter
        ):
            raise ValueError('Runtime proof did not pass on the exact qualified engine build/adapter')
        rows.append(
            {
                'adapter': adapter,
                'gpu': result['gpu'],
                'vendor_id': result['vendor_id'],
                'device_id': result['device_id'],
                'driver_version': result['driver_version'],
                'backend': result['backend'],
                'shader_output_hash': result['output_hash'],
                'cases': len(result['cases']),
                'proof_sha256': digest(folder / 'runtime-proof.json'),
            }
        )
    value = {
        'schemaVersion': 1,
        'cook_qualification_sha256': digest(root / 'qualification.json'),
        'context_id': qualification['context_id'],
        'variant': qualification['good'],
        'game_runtime_verified': True,
        'exact_selected_shader_verified': True,
        'configurations': rows,
        'benchmarked': False,
        'gain_claim': None,
    }
    write_json(root / 'runtime-qualification.json', value)
    write_json(
        root / 'packaged/checksums.json',
        {
            f.relative_to(root / 'packaged').as_posix(): digest(f)
            for f in sorted((root / 'packaged').rglob('*'))
            if f.is_file()
        },
    )
    print(json.dumps(value, indent=2))


if __name__ == '__main__':
    main()
