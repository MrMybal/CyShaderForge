"""Persistent local desktop identity; tokens are never exported as experiment data."""

from pathlib import Path
import os


def local_actor(runtime):
    if os.getenv("CYTOOLS_TOKEN"):
        return runtime.authenticate(os.environ["CYTOOLS_TOKEN"])
    token_file = runtime.root / "local-client.token"
    if token_file.exists():
        return runtime.authenticate(token_file.read_text(encoding="utf-8").strip())
    token = runtime.create_client("Local CLI and desktop")["token"]
    token_file.write_text(token, encoding="utf-8")
    return runtime.authenticate(token)
