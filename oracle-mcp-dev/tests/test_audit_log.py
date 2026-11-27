"""The Audit Log: one record per Tool call, and never a copy of the data.

Everything here goes through a Tool call or the audited-Tool wrapper: a call in,
a log file out. The stand-in database is the only injected dependency.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

import pytest

from oracle_dev_mcp.audit import AuditLog, ToolRefused, audit_tool, default_path
from oracle_dev_mcp.server import build_server

from fake_database import FakeConnection, sample_objects


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def server_over(connection, log_path: Path):
    return build_server(
        connect=lambda: connection,
        warn=lambda _: None,
        audit=AuditLog(log_path, warn=lambda _: None),
    )


def test_a_successful_call_appends_exactly_one_record(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {})

    written = records(log)
    assert len(written) == 1
    record = written[0]
    assert record["tool"] == "list_objects"
    assert record["parameters"] == {}
    assert record["outcome"] == "ok"
    assert record["row_count"] == 5
    assert record["duration_ms"] >= 0
    assert datetime.fromisoformat(record["time"]).tzinfo is not None


def test_the_record_carries_the_parameters_the_caller_passed(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {"owner": "PKP", "limit": 2})

    record = records(log)[0]
    assert record["parameters"] == {"owner": "PKP", "limit": 2}


def test_a_call_that_produces_rows_records_how_many(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {"owner": "PKP"})

    assert records(log)[0]["row_count"] == 4


def test_no_result_data_ever_appears_in_a_record(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {})
    call(server, "list_objects", {"owner": "HR"})

    raw = log.read_text(encoding="utf-8")
    for value in (
        "TICKETS",
        "PKG_TICKETS",
        "V_TICKET_SUMMARY",
        "EMPLOYEES",
        "VALID",
        "INVALID",
        "2026-05-20",
        "2026-03-04",
    ):
        assert value not in raw


def test_a_refused_call_records_its_reason(tmp_path):
    log = tmp_path / "audit.jsonl"
    audit = AuditLog(log, warn=lambda _: None)

    def refused_tool(query: str):
        raise ToolRefused("not a single SELECT or WITH statement")

    wrapped = audit_tool(audit, "run_query", refused_tool)

    with pytest.raises(ToolRefused):
        wrapped(query="DELETE FROM tickets")

    record = records(log)[0]
    assert record["tool"] == "run_query"
    assert record["outcome"] == "refused"
    assert record["refusal_reason"] == "not a single SELECT or WITH statement"
    assert record["row_count"] is None
    assert record["parameters"] == {"query": "DELETE FROM tickets"}


def test_a_failing_call_is_recorded_and_still_raises(tmp_path):
    log = tmp_path / "audit.jsonl"
    audit = AuditLog(log, warn=lambda _: None)

    def broken_tool():
        raise RuntimeError("ORA-00942: table or view does not exist")

    wrapped = audit_tool(audit, "run_query", broken_tool)

    with pytest.raises(RuntimeError):
        wrapped()

    record = records(log)[0]
    assert record["outcome"] == "error"
    assert "ORA-00942" in record["error"]


def test_the_log_is_append_only(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {})
    first = log.read_text(encoding="utf-8").splitlines()[0]

    call(server, "list_objects", {"owner": "HR"})

    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0] == first


def test_the_log_has_one_line_per_call(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    for _ in range(3):
        call(server, "list_objects", {})

    assert len(log.read_text(encoding="utf-8").splitlines()) == 3


def test_the_default_location_is_the_local_application_data_of_the_user(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    path = default_path()

    assert path == tmp_path / "appdata" / "oracle-mcp-dev" / "audit.jsonl"
    assert not path.is_relative_to(Path.cwd())


def test_the_log_directory_is_created_on_first_write(tmp_path):
    log = tmp_path / "nested" / "deeper" / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {})

    assert log.exists()


def test_a_refused_call_reaches_the_database_zero_times(tmp_path):
    """Refusal is recorded and carries no risk: the stand-in is never touched."""
    log = tmp_path / "audit.jsonl"
    connection = FakeConnection(sample_objects())
    server = server_over(connection, log)

    def guard(query: str):
        raise ToolRefused("statement is not a single SELECT or WITH")

    # A Tool of its own, so the check is about the wrapper rather than about
    # which Tools the server happens to offer.
    server.add_tool(
        audit_tool(AuditLog(log, warn=lambda _: None), "refusing_tool", guard),
        name="refusing_tool",
    )

    # The MCP SDK re-wraps whatever a Tool raises, so the type reaching the
    # client is the SDK's, not ToolRefused; the log is what this test is about.
    with pytest.raises(Exception):
        call(server, "refusing_tool", {"query": "COMMIT"})

    record = [row for row in records(log) if row["tool"] == "refusing_tool"][0]
    assert record["outcome"] == "refused"
    assert record["refusal_reason"] == "statement is not a single SELECT or WITH"
    assert connection.contacts == []


def test_every_call_across_tools_is_recorded_in_order(tmp_path):
    log = tmp_path / "audit.jsonl"
    server = server_over(FakeConnection(sample_objects()), log)

    call(server, "list_objects", {})
    call(server, "list_objects", {"owner": "HR"})

    assert [row["tool"] for row in records(log)] == ["list_objects", "list_objects"]
    times = [row["time"] for row in records(log)]
    assert times == sorted(times)
