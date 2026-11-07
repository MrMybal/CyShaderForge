"""Prepare a separate, storage-bounded emissive/opacity performance workload."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.material_projection import prepare_projection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--cases', required=True, nargs='+')
    parser.add_argument('--benchmark-cases', nargs='+')
    parser.add_argument('--width', type=int, default=128)
    parser.add_argument('--height', type=int, default=128)
    parser.add_argument('--budget-mib', type=int, default=32)
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument(
        '--projection',
        choices=['emissive', 'surface'],
        default='emissive',
        help='surface keeps BaseColor/Normal/Roughness/Metallic live in the projected frame',
    )
    args = parser.parse_args()
    result = prepare_projection(
        args.project,
        args.destination,
        cases=args.cases,
        benchmark_cases=args.benchmark_cases,
        width=args.width,
        height=args.height,
        candidate=args.candidate,
        budget_bytes=args.budget_mib * 1024**2,
        plan_only=args.plan_only,
        projection=args.projection,
    )
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
