"""The Guard: what may run at all, decided before the database is contacted.

Everything goes through the Tool call seam. The stand-in database records every
contact, so "refused" and "never reached the database" are both observable.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from oracle_dev_mcp.audit import AuditLog
from oracle_dev_mcp.server import build_server

from fake_database import FakeConnection, sample_objects


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def unwrap(result):
    return result.structured_content


def query_server(log_path: Path | None = None):
    connection = FakeConnection(objects=sample_objects(), columns=["N"], rows=[(1,)])
    audit = AuditLog(log_path, warn=lambda _: None) if log_path else AuditLog(warn=lambda _: None)
    return connection, build_server(
        connect=lambda: connection,
        warn=lambda _: None,
        audit=audit,
    )


def test_a_statement_that_is_not_a_select_or_with_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "DELETE FROM tickets"})

    assert "SELECT" in str(refused.value)
    assert connection.contacts == []


def test_a_comment_before_the_statement_does_not_fool_the_check():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "-- a harmless-looking note\nDROP TABLE tickets"})

    assert "DROP" in str(refused.value)
    assert connection.contacts == []


def test_a_block_comment_before_the_statement_does_not_fool_the_check():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "/* just looking */ TRUNCATE TABLE tickets"})

    assert connection.contacts == []


def test_a_comment_before_a_select_is_accepted():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "-- explain plan\nSELECT 1 FROM dual"}))

    assert payload["rows"] == [[1]]
    assert connection.contacts[-1][0] == "-- explain plan\nSELECT 1 FROM dual"


def test_a_separator_in_the_middle_is_refused_so_nothing_can_be_smuggled():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "SELECT 1 FROM dual; DROP TABLE tickets"})

    assert "one statement" in str(refused.value)
    assert connection.contacts == []


def test_a_trailing_terminator_is_not_a_second_statement():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual;"}))

    assert payload["rows"] == [[1]]
    assert payload["error"] is None


def test_a_separator_ending_a_comment_is_not_a_second_statement():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual -- note; more\n"}))

    assert payload["rows"] == [[1]]


def test_select_for_update_is_refused_so_no_rows_are_locked():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "SELECT id FROM tickets FOR UPDATE"})

    assert "FOR UPDATE" in str(refused.value).upper()
    assert connection.contacts == []


def test_for_update_is_refused_across_a_line_break_and_in_mixed_case():
    connection, server = query_server()

    for query in ("SELECT id FROM tickets FOR\n UPDATE", "select id from tickets for update nowait"):
        with pytest.raises(ToolError):
            call(server, "run_query", {"query": query})

    assert connection.contacts == []


def test_the_words_for_update_inside_a_literal_are_not_a_refusal():
    connection, server = query_server()

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT 'do not use FOR UPDATE here' AS advice FROM dual"})
    )

    assert payload["error"] is None


def test_an_optimizer_hint_does_not_cause_a_refusal():
    connection, server = query_server()

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT /*+ INDEX(tickets IDX_TICKETS) */ id FROM tickets"})
    )

    assert payload["rows"] == [[1]]
    assert payload["error"] is None
    assert connection.contacts[-1][0].startswith("SELECT /*+ INDEX")


def test_a_hint_before_a_with_statement_does_not_cause_a_refusal():
    connection, server = query_server()

    payload = unwrap(
        call(server, "run_query", {"query": "WITH /*+ MATERIALIZE */ cte AS (SELECT 1 n FROM dual) SELECT n FROM cte"})
    )

    assert payload["rows"] == [[1]]


def test_an_empty_submission_is_refused_rather_than_sent():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "   "})

    assert connection.contacts == []


def test_a_submission_that_is_only_a_comment_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "-- nothing to run"})

    assert connection.contacts == []


def test_a_refusal_is_recorded_with_its_reason_and_zero_contact(tmp_path):
    log = tmp_path / "audit.jsonl"
    connection, server = query_server(log)

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "DELETE FROM tickets"})

    record = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert record["tool"] == "run_query"
    assert record["outcome"] == "refused"
    assert "SELECT" in record["refusal_reason"]
    assert connection.contacts == []


def test_every_refusal_rule_returns_a_reason_naming_what_to_change():
    """Each refusal has to be actionable, or Claude just retries the same query."""
    _, server = query_server()

    for query, expected in (
        ("DELETE FROM tickets", "SELECT"),
        ("-- note\nDROP TABLE tickets", "DROP"),
        ("SELECT 1 FROM dual; DELETE FROM tickets", "one statement"),
        ("SELECT id FROM tickets FOR UPDATE", "FOR UPDATE"),
        ("   ", "empty"),
    ):
        with pytest.raises(ToolError) as refused:
            call(server, "run_query", {"query": query})
        assert expected.lower() in str(refused.value).lower(), query


def test_an_accepted_query_still_runs_read_only_and_rolled_back():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT 1 FROM dual"}))

    assert payload["read_only_transaction"] is True
    assert connection.rollbacks >= 1


def test_an_oracle_q_quoted_literal_does_not_cause_a_false_refusal():
    """q'[it's fine]' is one literal; the quote inside it must not end it early."""
    connection, server = query_server()
    query = "SELECT q'[it's a note; not a statement]' AS note FROM dual"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None
    assert connection.contacts[-1][0] == query


def test_a_separator_after_a_q_quoted_literal_is_still_caught():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT q'[it's]' FROM dual; DROP TABLE tickets"})

    assert connection.contacts == []


def test_a_double_quoted_identifier_does_not_cause_a_false_refusal():
    """A quoted identifier may hold a ; or the words FOR UPDATE; it is a name."""
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": 'SELECT "a;b", "FOR UPDATE" FROM t'}))

    assert payload["error"] is None


def test_a_separator_inside_a_double_quoted_identifier_is_still_caught_afterwards():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": 'SELECT "a;b" FROM dual; DROP TABLE tickets'})

    assert connection.contacts == []


def test_an_identifier_ending_in_q_before_a_literal_is_not_an_alternative_quote():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT seq'x' FROM dual"}))

    assert payload["error"] is None


def test_a_national_alternative_quote_does_not_smuggle_a_second_statement():
    """NQ'[it's]' is one literal: the apostrophe inside it ends nothing."""
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT NQ'[it's]' FROM dual; DROP TABLE tickets"})

    assert connection.contacts == []


def test_a_national_alternative_quote_alone_is_accepted():
    connection, server = query_server()
    query = "SELECT nq'[O'Brien; not a statement]' FROM dual"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None
    assert connection.contacts[-1][0] == query


def test_a_line_comment_ends_at_a_carriage_return_too():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT 1 FROM dual -- x\r; DROP TABLE tickets"})

    assert connection.contacts == []


def test_a_comment_only_submission_says_it_is_comments_rather_than_empty():
    _, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "-- nothing to run"})

    assert "comment" in str(refused.value).lower()


# --------------------------------------------------------------------------
# Rule 3: write and structure-changing keywords, outside text literals
# --------------------------------------------------------------------------

BLOCKED_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "GRANT",
    "COMMIT",
    "CALL",
    "BEGIN",
    "DECLARE",
    "EXECUTE",
)


@pytest.mark.parametrize("keyword", BLOCKED_KEYWORDS)
def test_each_blocked_keyword_is_refused_outside_a_literal(keyword):
    """A keyword that rides along inside an otherwise valid SELECT is caught."""
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": f"SELECT 1 FROM dual WHERE 1 = 1 {keyword} x"})

    assert keyword in str(refused.value).upper()
    assert connection.contacts == []


@pytest.mark.parametrize("keyword", BLOCKED_KEYWORDS)
def test_each_blocked_keyword_inside_a_text_literal_is_not_a_refusal(keyword):
    connection, server = query_server()
    query = f"SELECT '{keyword} is only a note' AS note FROM dual"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None
    assert connection.contacts[-1][0] == query


@pytest.mark.parametrize("keyword", BLOCKED_KEYWORDS)
def test_each_blocked_keyword_inside_a_comment_is_not_a_refusal(keyword):
    connection, server = query_server()
    query = f"SELECT 1 FROM dual -- remember to {keyword} nothing\n"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["rows"] == [[1]]
    assert connection.contacts[-1][0] == query


def test_a_keyword_shaped_column_name_is_not_refused():
    """``created_at`` and ``update_count`` are names; only whole words count."""
    connection, server = query_server()

    payload = unwrap(
        call(server, "run_query", {"query": "SELECT created_at, update_count, delete_flag FROM tickets"})
    )

    assert payload["error"] is None


def test_a_keyword_in_a_double_quoted_identifier_is_not_refused():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": 'SELECT "UPDATED_BY", "DROP_DATE" FROM tickets'}))

    assert payload["error"] is None


def test_a_cte_that_smuggles_a_delete_is_refused():
    """A WITH clause may contain DML, so an accepted prefix is not enough."""
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "WITH gone AS (DELETE FROM tickets RETURNING id) SELECT * FROM gone"})

    assert "DELETE" in str(refused.value).upper()
    assert connection.contacts == []


def test_a_keyword_after_a_national_literal_is_still_caught():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT NQ'[it''s]' FROM dual UNION ALL SELECT 1 FROM dual DROP x"})

    assert connection.contacts == []


def test_a_keyword_after_a_custom_delimited_literal_is_still_caught():
    """q'X...X' is one literal; what follows it is code again."""
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT q'Xit''sX' FROM dual DROP TABLE tickets"})

    assert connection.contacts == []


def test_a_keyword_inside_a_custom_delimited_literal_is_not_a_refusal():
    connection, server = query_server()
    query = "SELECT q'X; DROP TABLE ticketsX' AS note FROM dual"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None


def test_a_keyword_in_a_hint_comment_is_not_a_refusal():
    """Hints are comments; the words inside one are not statements."""
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT /*+ INDEX(t) DELETE */ 1 FROM dual"}))

    assert payload["rows"] == [[1]]


def test_oracle_block_comments_do_not_nest_so_the_keyword_after_is_caught():
    """``/* /* */`` closes at the first ``*/``, so what follows is code to Oracle too."""
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "SELECT 1 FROM dual /* /* */ DROP TABLE tickets"})

    assert "DROP" in str(refused.value).upper()
    assert connection.contacts == []


def test_a_keyword_after_a_line_comment_ended_by_carriage_return_is_caught():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT 1 FROM dual -- note\rDELETE FROM tickets"})

    assert connection.contacts == []


def test_a_keyword_as_a_quoted_alias_is_not_a_refusal():
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": 'SELECT 1 "DROP" FROM dual'}))

    assert payload["error"] is None


# --------------------------------------------------------------------------
# Rule 4: built-in packages, submitted queries only
# --------------------------------------------------------------------------


def test_a_dbms_reference_in_a_submitted_query_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "SELECT DBMS_XMLGEN.GETXML('SELECT 1 FROM dual') FROM dual"})

    assert "DBMS_XMLGEN" in str(refused.value).upper()
    assert connection.contacts == []


def test_a_utl_reference_in_a_submitted_query_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "SELECT UTL_HTTP.REQUEST('http://example.com') FROM dual"})

    assert "UTL_HTTP" in str(refused.value).upper()
    assert connection.contacts == []


def test_a_lowercase_dbms_reference_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "select dbms_lock.sleep(10) from dual"})

    assert connection.contacts == []


def test_a_dbms_name_inside_a_text_literal_is_not_refused():
    connection, server = query_server()
    query = "SELECT 'DBMS_XMLGEN.GETXML and UTL_HTTP are refused' AS note FROM dual"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None


def test_a_dbms_name_inside_a_comment_is_not_refused():
    connection, server = query_server()
    query = "SELECT 1 FROM dual /* UTL_FILE is refused */\n"

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["rows"] == [[1]]


def test_a_dbms_name_inside_a_quoted_identifier_is_not_refused():
    """A column genuinely named DBMS_X is a name, not a call."""
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": 'SELECT "DBMS_FLAG" FROM tickets'}))

    assert payload["error"] is None


def test_a_table_merely_named_with_a_builtin_prefix_is_still_readable():
    """Only a package *reference* is refused; a table that happens to share the prefix is not."""
    connection, server = query_server()

    payload = unwrap(call(server, "run_query", {"query": "SELECT * FROM utl_log_entries"}))

    assert payload["error"] is None
    assert connection.contacts[-1][0] == "SELECT * FROM utl_log_entries"


def test_a_quoted_builtin_package_reference_is_refused():
    """Oracle resolves "DBMS_XMLGEN".GETXML to the built-in, so quoting is no disguise."""
    connection, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": 'SELECT "DBMS_XMLGEN".GETXML(\'SELECT 1 FROM dual\') FROM dual'})

    assert "DBMS_XMLGEN" in str(refused.value).upper()
    assert connection.contacts == []


def test_a_builtin_reference_with_space_or_newline_before_the_dot_is_refused():
    """Whitespace around the qualifier dot is legal SQL and must not be a gap."""
    connection, server = query_server()

    for query in (
        "SELECT DBMS_XMLGEN . GETXML(1) FROM dual",
        "SELECT DBMS_XMLGEN\n.GETXML(1) FROM dual",
        "SELECT DBMS_XMLGEN\t.GETXML(1) FROM dual",
    ):
        with pytest.raises(ToolError):
            call(server, "run_query", {"query": query})
        assert connection.contacts == [], query


def test_a_builtin_reference_after_a_comment_is_refused():
    connection, server = query_server()

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT DBMS_XMLGEN/* c */.GETXML(1) FROM dual"})

    assert connection.contacts == []


# --------------------------------------------------------------------------
# The rules name what caught them, and the DDL Tool is untouched
# --------------------------------------------------------------------------


def test_a_keyword_refusal_names_the_keyword_it_caught():
    _, server = query_server()

    with pytest.raises(ToolError) as refused:
        call(server, "run_query", {"query": "-- go\nSELECT 1 FROM dual MERGE INTO t USING d ON (1=1)"})

    assert "MERGE" in str(refused.value).upper()


def test_a_builtin_refusal_names_the_package_it_caught(tmp_path):
    log = tmp_path / "audit.jsonl"
    connection, server = query_server(log)

    with pytest.raises(ToolError):
        call(server, "run_query", {"query": "SELECT UTL_INADDR.GET_HOST_NAME FROM dual"})

    record = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert record["outcome"] == "refused"
    assert "UTL_INADDR" in record["refusal_reason"].upper()
    assert connection.contacts == []


def test_the_guard_leaves_a_query_without_blocked_words_alone():
    """Recording a positive case so the new rules cannot refuse ordinary reads."""
    connection, server = query_server()
    query = (
        "SELECT t.id, t.created_at FROM tickets t "
        "WHERE t.status = 'OPEN' ORDER BY t.created_at DESC"
    )

    payload = unwrap(call(server, "run_query", {"query": query}))

    assert payload["error"] is None
    assert connection.contacts[-1][0] == query


def test_the_builtin_package_rule_does_not_touch_the_other_tools():
    """Rule 4 is about submitted queries; a listing is not a query and is not screened.

    The DDL Tool will reach the metadata facility with DBMS_METADATA internally,
    so no Tool other than run query may have this rule applied to its arguments.
    """
    connection, server = query_server()

    payload = unwrap(call(server, "list_objects", {"name_pattern": "DBMS_%", "owner": "SYS"}))

    assert payload["objects"] == []
    assert "all_objects" in connection.contacts[-1][0].lower()
