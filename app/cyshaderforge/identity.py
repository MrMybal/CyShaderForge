"""Persistent local desktop identity; tokens are never exported as experiment data."""

import os


def local_actor(runtime, *, use_environment=True):
    token = (os.getenv("CYSF_CLIENT_TOKEN") or os.getenv("CYTOOLS_TOKEN")) if use_environment else None
    if token:
        return runtime.authenticate(token)
    token_file = runtime.root / "local-client.token"
    if token_file.exists():
        return runtime.authenticate(token_file.read_text(encoding="utf-8").strip())
    token = runtime.create_client("Local CLI and desktop")["token"]
    token_file.write_text(token, encoding="utf-8")
    return runtime.authenticate(token)
