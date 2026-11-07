from cyshaderforge.tool import create_runtime
from cytools_core.transports.cli import run_cli

if __name__ == "__main__":
    raise SystemExit(run_cli(create_runtime))
