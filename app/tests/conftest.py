from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def isolate_transformation_memory(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_MEMORY_DIR', str(tmp_path / 'transformation-memory'))
    monkeypatch.setenv('CYSF_FUNCTION_INDEX_DIR', str(tmp_path / 'function-index'))
