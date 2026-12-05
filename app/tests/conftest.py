from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def isolate_transformation_memory(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_MEMORY_DIR', str(tmp_path / 'transformation-memory'))
    monkeypatch.setenv('CYSF_FUNCTION_INDEX_DIR', str(tmp_path / 'function-index'))
    # Existing suites exercise the compatibility catalogue. The 0.8 integration
    # suite explicitly selects the compact catalogue and both gateway modes.
    monkeypatch.setenv('CYSF_MCP_DEFERRED_TOOLS', '0')
    monkeypatch.setenv('CYSF_MCP_CODE_MODE', '0')
    monkeypatch.setenv('CYSF_MCP_DOCUMENTATION', '0')
