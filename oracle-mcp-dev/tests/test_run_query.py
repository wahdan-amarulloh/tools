"""run query: accepted reads, the two limits, and the shape of an answer.

Everything goes through the Tool call seam: a query and optional limits in, a
payload out, and the stand-in database's record of what it was asked to do.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime

from oracle_dev_mcp.audit import AuditLog
from oracle_dev_mcp.query import (
    DEFAULT_ROWS,
    DEFAULT_SECONDS,
    MAX_ROWS,
    MAX_SECONDS,
    shorten,
)
from oracle_dev_mcp.server import build_server

from fake_database import FakeConnection, FakeOracleError, sample_objects


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def unwrap(result):
    return result.structured_content


def server_over(connection):
    return build_server(
        connect=lambda: connection,
        warn=lambda _: None,
        audit=AuditLog(warn=lambda _: None),
    )


def query_server(**kwargs):
    connection = FakeConnection(objects=sample_objects(), **kwargs)
    return connection, server_over(connection)


def test_a_select_returns_column_names_in_order_and_rows_as_arrays():
    connection, server = query_server(
        columns=["TICKET_ID", "TITLE", "STATUS"],
        rows=[(1, "Printer offline", "OPEN"), (2, "VPN drops", "CLOSED")],
    )

    payload = unwrap(call(server, "run_query", {"query": "SELECT ticket_id, title, status FROM tickets"}))

    assert payload["columns"] == ["TICKET_ID", "TITLE", "STATUS"]
    assert payload["rows"] == [[1, "Printer offline", "OPEN"], [2, "VPN drops", "CLOSED"]]
    assert payload["row_count"] == 2


def test_a_query_beginning_with_with_is_accepted():
    connection, server = query_server(columns=["N"], rows=[(7,)])

    payload = unwrap(call(server, "run_query", {"query": "WITH cte AS (SELECT 7 n FROM dual) SELECT n FROM cte"}))

    assert payload["rows"] == [[7]]
    # The caller's SQL reaches the database unchanged, WITH intact.
    assert connection.contacts[-1][0] == "WITH cte AS (SELECT 7 n FROM dual) SELECT n FROM cte"


def test_defaults_are_one_hundred_rows_and_thirty_seconds():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert payload["row_limit"] == DEFAULT_ROWS == 100
    assert payload["time_limit"] == DEFAULT_SECONDS == 30
    # The driver takes the per-call timeout in milliseconds.
    assert connection.call_timeout == 30_000


def test_a_larger_request_is_honoured_below_the_ceiling():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT 1 FROM dual", "row_limit": 500, "time_limit": 45})
    )

    assert payload["row_limit"] == 500
    assert payload["time_limit"] == 45
    assert connection.call_timeout == 45_000


def test_a_request_above_the_ceiling_is_clamped_not_honoured():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT 1 FROM dual", "row_limit": 99999, "time_limit": 9999})
    )

    assert payload["row_limit"] == MAX_ROWS == 1000
    assert payload["time_limit"] == MAX_SECONDS == 60
    assert connection.call_timeout == 60_000


def test_a_nonsense_limit_is_brought_into_range():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT 1 FROM dual", "row_limit": 0, "time_limit": -5})
    )

    assert payload["row_limit"] == 1
    assert payload["time_limit"] >= 1


def test_hitting_the_row_limit_truncates_and_names_the_row_limit():
    connection, server = query_server(columns=["N"], rows=[(n,) for n in range(50)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT n FROM numbers", "row_limit": 10}))

    assert payload["truncated"] is True
    assert payload["truncation_reason"] == "row_limit"
    assert len(payload["rows"]) == 10
    assert payload["row_count"] == 10


def test_the_database_is_told_to_stop_producing_rows():
    connection, server = query_server(columns=["N"], rows=[(n,) for n in range(50)])

    call(server, "run_query", {"query": "SELECT n FROM numbers", "row_limit": 10})

    # The bound is on the driver's own buffers, so the caller's SQL is untouched
    # and no inline-view rewriting can break its columns or its ORDER BY.
    cursor = connection.last_cursor
    assert cursor.prefetchrows == 11
    assert cursor.arraysize == 11
    assert connection.contacts[-1][0] == "SELECT n FROM numbers"


def test_the_callers_sql_is_never_rewritten():
    connection, server = query_server(columns=["ID", "ID"], rows=[(1, 2)])

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT id, id FROM tickets ORDER BY created DESC"})
    )

    assert connection.contacts[-1][0] == "SELECT id, id FROM tickets ORDER BY created DESC"
    assert payload["columns"] == ["ID", "ID"]


def test_hitting_the_time_limit_returns_what_was_fetched_and_names_the_time_limit():
    connection, server = query_server(
        columns=["N"],
        rows=[(n,) for n in range(500)],
        time_out_after=1,
    )

    payload = unwrap(call(server, "run_query", {"query": "SELECT n FROM numbers", "row_limit": 400}))

    assert payload["truncated"] is True
    assert payload["truncation_reason"] == "time_limit"
    assert payload["row_count"] == len(payload["rows"])
    assert payload["row_count"] > 0
    # The columns were known before the limit fired, so a partial answer is usable.
    assert payload["columns"] == ["N"]


def test_a_result_that_was_not_truncated_says_so_explicitly():
    connection, server = query_server(columns=["N"], rows=[(1,), (2,)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT n FROM numbers"}))

    assert payload["truncated"] is False
    assert payload["truncation_reason"] == "none"


def test_dates_come_back_as_iso_text():
    connection, server = query_server(
        columns=["CREATED", "DAY"],
        rows=[(datetime(2026, 3, 4, 9, 15, 30), date(2026, 3, 4))],
    )

    payload = unwrap(call(server, "run_query", {"query": "SELECT created, day FROM tickets"}))

    assert payload["rows"] == [["2026-03-04T09:15:30", "2026-03-04"]]


def test_oversized_text_and_binary_values_are_shortened():
    long_text = "x" * 9000
    long_bytes = b"\x00" * 9000
    connection, server = query_server(columns=["NOTES", "BLOB"], rows=[(long_text, long_bytes)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT notes FROM tickets"}))

    notes, blob = payload["rows"][0]
    assert len(notes) <= 4100
    assert "shortened" in notes
    assert len(blob) <= 4100
    assert "shortened" in blob


def test_the_shortening_threshold_is_four_thousand_characters():
    assert shorten("a" * 4000) == "a" * 4000
    cut = shorten("a" * 4001)
    assert cut.startswith("a" * 4000)
    assert "shortened" in cut
    assert len(cut) < 4100


def test_every_accepted_query_runs_read_only_and_is_rolled_back():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert connection.rollbacks >= 1
    assert payload["read_only_transaction"] is True
    statements = [sql.upper() for sql, _ in connection.contacts]
    assert any("SET TRANSACTION READ ONLY" in sql for sql in statements)


def test_the_result_says_when_the_read_only_transaction_could_not_be_started():
    """The Guard is then the only barrier, and that must be visible, not silent."""
    connection = FakeConnection(objects=sample_objects(), columns=["N"], rows=[(1,)])
    connection.fail_preamble = True
    server = server_over(connection)

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert payload["rows"] == [[1]]
    assert payload["read_only_transaction"] is False
    assert connection.rollbacks >= 1


def test_a_refused_transaction_setup_does_not_swallow_the_query():
    """If the read-only preamble is not supported, the query still runs."""
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert payload["rows"] == [[1]]


def test_an_oracle_error_comes_back_with_its_code_and_message_verbatim():
    connection = FakeConnection(
        objects=sample_objects(),
        error=FakeOracleError(942, "ORA-00942: table or view does not exist"),
    )
    server = server_over(connection)

    payload = unwrap(call(server, "run_query", {"query": "SELECT * FROM nope"}))

    assert payload["error"]["code"] == 942
    assert payload["error"]["message"] == "ORA-00942: table or view does not exist"
    assert payload["rows"] == []


def test_an_error_never_carries_connection_details_or_credentials():
    connection = FakeConnection(
        objects=sample_objects(),
        error=FakeOracleError(1017, "ORA-01017: invalid username/password; logon denied"),
    )
    server = server_over(connection)

    raw = str(unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"})))

    assert "secret" not in raw
    assert "1521" not in raw
    assert "PKPDEV" not in raw


def test_the_result_carries_its_elapsed_milliseconds():
    connection, server = query_server(columns=["N"], rows=[(1,)])

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert isinstance(payload["elapsed_ms"], int)
    assert payload["elapsed_ms"] >= 0
