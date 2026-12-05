"""Run independent pytest shards with isolated temp roots and no extra runner dependency."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dll', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 17))
    parser.add_argument('--reports', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    # A new run owns its temp roots; pytest never removes a pre-existing directory.
    reports = args.reports.resolve() / uuid4().hex
    reports.mkdir(parents=True, exist_ok=False)
    files = sorted((root / 'app/tests').glob('test_*.py'))
    env = dict(
        os.environ,
        CYSF_CYMCP_DLL=str(args.dll.resolve()),
        CYSF_MCP_CODE_MODE='0',
        PYTHONUTF8='1',
        PYTHONIOENCODING='utf-8',
    )

    def run(index):
        log = reports / f'shard-{index}.log'
        report = reports / f'shard-{index}.xml'
        command = [
            sys.executable,
            '-m',
            'pytest',
            '-q',
            '-m',
            'not gpu and not unreal and not android',
            '--tb=short',
            '-p',
            'no:cacheprovider',
            '--basetemp',
            str(reports / f'tmp-{index}'),
            '--junitxml',
            str(report),
            *map(str, files[index :: args.workers]),
        ]
        with log.open('w', encoding='utf-8') as output:
            status = subprocess.run(
                command,
                cwd=root,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            ).returncode
        suites = ET.parse(report).getroot().findall('testsuite') if report.exists() else []
        counts = {
            key: sum(int(suite.get(key, 0)) for suite in suites) for key in ('tests', 'failures', 'errors', 'skipped')
        }
        row = dict(shard=index, status=status, log=str(log), **counts)
        print(json.dumps(row), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(run, range(args.workers)))
    summary = dict(workers=args.workers, dll=str(args.dll.resolve()), shards=results)
    (reports / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(f'Reports: {reports}', flush=True)
    return int(any(row['status'] for row in results))


if __name__ == '__main__':
    sys.exit(main())
