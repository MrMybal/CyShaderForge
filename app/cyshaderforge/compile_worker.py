"""DXC subprocess owned by the application's process worker (including descendants)."""

import json
import subprocess
import sys
import time
from pathlib import Path


def compiler_cwd(directory):
    # CreateProcess rejects long current directories even when DXC accepts the
    # extended source/output paths. Quoted HLSL includes resolve from the source
    # file; all compiler file arguments are absolute paths supplied by the host.
    path = Path(directory)
    while sys.platform == 'win32' and len(str(path)) > 240:
        if path.parent == path:
            return str(Path(__file__).resolve().parent)
        path = path.parent
    return str(path)


def main():
    p = json.load(sys.stdin)["parameters"]
    start = time.perf_counter()
    try:
        completed = subprocess.run(
            p["command"],
            cwd=compiler_cwd(p["cwd"]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
    except OSError as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "exit_code": None,
                    "stdout": "",
                    "stderr": str(error),
                    "compile_ms": (time.perf_counter() - start) * 1000,
                    "command": p["command"],
                }
            )
        )
        return
    print(
        json.dumps(
            {
                "ok": completed.returncode == 0,
                "exit_code": completed.returncode,
                "stdout": completed.stdout[-131072:],
                "stderr": completed.stderr[-131072:],
                "compile_ms": (time.perf_counter() - start) * 1000,
                "command": p["command"],
            }
        )
    )


if __name__ == "__main__":
    main()
