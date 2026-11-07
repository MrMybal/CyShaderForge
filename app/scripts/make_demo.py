"""Deterministic fixture files and an independent O(n) integer CPU oracle."""

from pathlib import Path
import random
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.project import write_json


def create(root: Path):
    data = root / "inputs"
    data.mkdir(parents=True, exist_ok=True)
    tests = []
    for id, n, kind in [
        ("one", 1, "random"),
        ("below_group", 63, "random"),
        ("one_group", 64, "random"),
        ("partial_group", 65, "random"),
        ("zeros", 257, "zeros"),
        ("overflow", 129, "max"),
        ("prime", 1021, "random"),
        ("medium", 65536, "random"),
        ("large", 262144, "random"),
    ]:
        rng = random.Random(8191 + n)
        values = [0 if kind == "zeros" else 0xFFFFFFFF if kind == "max" else rng.getrandbits(32) for _ in range(n)]
        total = sum(values[k % n] for k in range(32))
        expected = []
        for i in range(n):
            expected.append(total & 0xFFFFFFFF)
            total += values[(i + 32) % n] - values[i]
        (data / f"{id}.bin").write_bytes(struct.pack("<" + "I" * n, *values))
        (data / f"{id}.expected.bin").write_bytes(struct.pack("<" + "I" * n, *expected))
        tests.append(
            {
                "id": id,
                "count": n,
                "constants": [n, 0, 0, 0],
                "buffers": {
                    "Input": {"file": f"inputs/{id}.bin"},
                    "Output": {"generator": "fill", "value": 0xDEADBEEF},
                },
                "expected": {"Output": f"inputs/{id}.expected.bin"},
            }
        )
    project = {
        "schemaVersion": 1,
        "name": "32-tap integer stencil",
        "backend": "d3d12",
        "source": {
            "file": "shaders/original.hlsl",
            "dependencies": ["shaders/common.hlsli"],
            "entry": "main",
            "profile": "cs_6_0",
            "options": ["-O3", "-Ges"],
        },
        "resources": [
            {"name": "Input", "kind": "srv", "register": 0, "dtype": "uint32"},
            {"name": "Output", "kind": "uav", "register": 0, "dtype": "uint32"},
        ],
        "tests": tests,
        "comparison": {"absolute": 0, "relative": 0, "nonfinite": "reject"},
        "constraints": {
            "allow_precision_change": False,
            "allow_approximation": False,
            "allow_thread_group_change": True,
            "instructions": "Exact modulo-2^32 sum of 32 successive circular input elements. Preserve bindings and the bounds guard; no races or out-of-bounds access.",
        },
        "benchmark": {
            "cases": ["medium", "large"],
            "warmup": 10,
            "repetitions": 31,
            "rounds": 4,
            "max_cv": 0.1,
            "min_gain": 0.03,
        },
        "adjustable": {"threads_per_group": [32, 64, 128, 256]},
        "integration": {"producer": "standalone-demo", "revision": "1", "sourceMapping": []},
    }
    write_json(root / "project.cysf.json", project)
    write_json(root / "project.vulkan.cysf.json", {**project, "backend": "vulkan"})
    return root / "project.cysf.json"


if __name__ == "__main__":
    print(create(Path(__file__).resolve().parents[1] / "demo"))
