"""Bind the Android package receipt to its actual cook audit, without claiming runtime validation."""

import argparse
import json
from pathlib import Path

from cyshaderforge.project import digest, write_json
from cyshaderforge.unreal_cook import read_audit


def summarize(audit, engine_build, output):
    audit = Path(audit).resolve()
    result = read_audit(audit, require_status=True)
    version = json.loads(Path(engine_build).read_text(encoding='utf-8-sig'))
    prefix = f"{version['MajorVersion']}.{version['MinorVersion']}.{version['PatchVersion']}-"
    if not result['audit']['engine_version'].startswith(prefix):
        raise ValueError('Android cook audit differs from the requested engine build')
    result.update(
        schemaVersion=1,
        audit_directory=str(audit),
        files={p.name: digest(p) for p in sorted(audit.glob('*.json'))},
        runtime_validated=False,
        benchmarked=False,
        gain_claim=None,
    )
    write_json(Path(output), result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit', required=True, type=Path)
    parser.add_argument('--engine-build', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    summarize(args.audit, args.engine_build, args.output)
    print('Cook audit verified: ' + str(args.output))
