"""Make the tests directory importable so `from fake_database import ...` works."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def _audit_log_stays_out_of_the_real_profile(tmp_path, monkeypatch):
    """Point the default Audit Log at the test's temp folder.

    A test that builds a server without naming a log would otherwise append to
    the developer's real ``%LOCALAPPDATA%\\oracle-mcp-dev\\audit.jsonl``.
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
