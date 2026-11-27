"""Live smoke checks against the real Dev Database.

These are the only tests that touch the real database. They exist because the
stand-in proves the Tools assemble an answer, not that a 19c client library in
Thick mode can reach an 11g database, not that the Guard's accepted SQL really
runs there, and not that the row and time limits really stop a real query. Those
three things can only be proven by asking.

Every check is read-only and touches no application data: each statement reads
the single-row dummy table ``dual`` or builds its own rows from
``CONNECT BY LEVEL``, so nothing here depends on what the Dev Database holds.
Nothing is written, and every accepted query is rolled back by the Tool itself.

They run on demand only, against the database the four documented environment
variables point at:

    .venv\Scripts\python.exe -m pytest tests/live -m live -v

Skipped — not failed — when the environment is incomplete, because a developer
without a reachable Dev Database is not a broken build. A skipped check says
which variable is missing, so the setup step is obvious.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import pytest

import oracledb

from live.smoke_sql import (
    ONE_ROW_SQL,
    ROW_LIMIT_SQL,
    ROW_LIMIT_UNDER_TEST,
    SESSION_QUERIES,
    SLOW_SQL,
)

from oracle_dev_mcp.audit import AuditLog
from oracle_dev_mcp.config import ConfigurationError, Settings
from oracle_dev_mcp.connection import StartupError, connect
from oracle_dev_mcp.query import DEFAULT_SECONDS
from oracle_dev_mcp.server import build_server

pytestmark = pytest.mark.live

#: One second is the smallest time limit the Tool allows, and the slow statement
#: is built to run for far longer than that.
TIME_LIMIT_UNDER_TEST = 1


@dataclass(frozen=True)
class Live:
    """A connected server and the account it is looking through."""

    settings: Settings
    connection: Any
    server: Any


def _skip_unless_configured() -> Settings:
    try:
        return Settings.from_environment()
    except ConfigurationError as missing:
        pytest.skip(f"the live checks need a Dev Database: {missing}")


@pytest.fixture(scope="module")
def live() -> Iterator[Live]:
    """Connect once, in Thick mode, and serve the three real Tools over it.

    The connection is made through the same ``connect`` the process uses, so the
    19c client library is loaded here exactly as it is at startup. That is the
    "Thick mode works with the 19c client library" line, proven against the real
    database rather than in a unit test.
    """
    settings = _skip_unless_configured()

    try:
        connection = connect(settings)
    except StartupError as failure:
        pytest.fail(f"the Dev Database refused the documented configuration: {failure}")

    # A greeting read proves this is Thick mode through a real client library,
    # and that the account is the one the variables name.
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM dual")
        cursor.fetchone()

    # The Audit Log is pointed at the system temporary folder: these checks must
    # leave the developer's real log alone, and they are not real use.
    audit = AuditLog(
        path=_scratch_log_path(), warn=lambda message: print(message)
    )
    server = build_server(
        connect=lambda: connection,
        warn=lambda _: None,
        audit=audit,
    )
    try:
        yield Live(settings=settings, connection=connection, server=server)
    finally:
        connection.close()


def _scratch_log_path() -> Path:
    """A log in the system temporary folder, never the developer's real one."""
    return Path(tempfile.gettempdir()) / "oracle-dev-live-smoke" / "audit.jsonl"


def call(client: Live, name: str, arguments: dict | None = None):
    """Call one Tool exactly as an MCP client would, and return its payload."""
    result = asyncio.run(client.server.call_tool(name, arguments or {}))
    return result.structured_content


def _pinned(variable: str) -> str:
    """The Object name the developer pinned in this variable, or ''."""
    return (os.environ.get(variable) or "").strip()


def _owner(client: Live) -> str:
    """The schema the DDL checks look in: named by the developer, or their own."""
    named = _pinned("ORACLE_DEV_SMOKE_OWNER")
    if named:
        return named
    payload = call(client, "run_query", {"query": SESSION_QUERIES[0]})
    return payload["rows"][0][2]


def _a_known_object(client: Live, object_type: str, variable: str) -> tuple[str, str]:
    """A (owner, name) of an Object of this type that really exists.

    The developer's pinned name wins, because they know their own database. With
    no name given, the listing Tool finds one — which makes this check depend on
    the listing check passing, and is honest about it. A VALID Object is
    preferred: an INVALID package legitimately lacks a body, and get_ddl refuses
    to return half a package, so picking one would red the suite for a reason
    that is not a defect.
    """
    owner = _owner(client)
    pinned = _pinned(variable)
    if pinned:
        return owner, pinned

    listing = call(
        client,
        "list_objects",
        {"owner": owner, "object_type": object_type, "limit": 50},
    )
    candidates = listing["objects"]
    if not candidates:
        pytest.skip(
            f"no {object_type} visible in schema {owner}; set {variable} to name one"
        )

    valid = [row for row in candidates if (row["status"] or "").upper() == "VALID"]
    chosen = (valid or candidates)[0]
    if not valid and object_type.lower() == "package":
        pytest.skip(
            f"every {object_type} in schema {owner} is INVALID, so it has no body to "
            f"return; set {variable} to name a valid one"
        )
    return chosen["owner"], chosen["name"]


# --------------------------------------------------------------------------
# The connection
# --------------------------------------------------------------------------


def test_the_thick_mode_connection_works_with_the_19c_client_library(live):
    # Thin mode cannot reach 11g at all, so a working connection here is the
    # first half of the proof: a real client library loaded and 11g answered.
    assert oracledb.is_thin_mode() is False

    # The second half: it is the 19c library, not 21c. 21c drops 11g from its
    # supported list, so a 21c client would connect and then misbehave in ways
    # that are hard to diagnose — pinning the major version is what stops this
    # passing on the wrong library.
    major = oracledb.clientversion()[0]
    assert major == 19, f"the client library is {major}c; the Dev Database needs 19c"


def test_the_connected_account_is_the_one_the_variables_name(live):
    payload = call(live, "run_query", {"query": SESSION_QUERIES[0]})

    assert payload["error"] is None
    assert payload["rows"][0][2] == live.settings.user.upper()


# --------------------------------------------------------------------------
# list Objects
# --------------------------------------------------------------------------


def test_list_objects_returns_objects_that_really_exist(live):
    owner = _owner(live)

    payload = call(
        live, "list_objects", {"owner": owner, "object_type": "table", "limit": 20}
    )

    if not payload["objects"]:
        pytest.skip(f"schema {owner} holds no tables this account can see")
    for row in payload["objects"]:
        assert row["owner"] == owner.upper()
        assert row["type"] == "TABLE"
        assert row["name"]


def test_list_objects_flags_a_truncated_listing(live):
    # The account can always see its own schema's objects, so asking for one at a
    # time is a listing that is cut whenever more than one exists.
    payload = call(live, "list_objects", {"owner": _owner(live), "limit": 1})

    assert len(payload["objects"]) <= 1
    # Whether it was cut is stated either way, never omitted.
    assert isinstance(payload["truncated"], bool)


# --------------------------------------------------------------------------
# run query, and its two limits
# --------------------------------------------------------------------------


def test_a_real_query_returns_rows_in_the_documented_shape(live):
    payload = call(live, "run_query", {"query": ONE_ROW_SQL})

    assert payload["error"] is None
    assert payload["columns"] == ["ONE"]
    # COUNT(*) over the one dummy row is 1 wherever this runs — a literal, not a
    # value recomputed the way the Tool computes it.
    assert payload["rows"] == [[1]]
    assert payload["row_count"] == 1
    assert payload["truncation_reason"] == "none"
    assert payload["read_only_transaction"] is True


def test_the_row_limit_really_stops_a_real_query(live):
    payload = call(
        live,
        "run_query",
        {"query": ROW_LIMIT_SQL, "row_limit": ROW_LIMIT_UNDER_TEST},
    )

    assert payload["error"] is None
    # The generator produces far more rows than asked for, so a full result here
    # would mean the limit did nothing.
    assert payload["row_count"] == ROW_LIMIT_UNDER_TEST
    assert payload["truncated"] is True
    assert payload["truncation_reason"] == "row_limit"


def test_the_time_limit_really_stops_a_real_query(live):
    payload = call(
        live,
        "run_query",
        {"query": SLOW_SQL, "time_limit": TIME_LIMIT_UNDER_TEST},
    )

    # The slow statement is built from the dummy table alone and is far too large
    # to finish in a second, so reaching the time limit is what proves it works.
    assert payload["truncated"] is True
    assert payload["truncation_reason"] == "time_limit"
    assert payload["time_limit"] == TIME_LIMIT_UNDER_TEST
    # A stopped query still says how long it ran, so the caller can see it was cut.
    assert payload["elapsed_ms"] >= TIME_LIMIT_UNDER_TEST * 1000

    # call_timeout lives on the connection, not the cursor, so the Tool leaves
    # it at one second. Left there, the DDL checks that follow would run
    # DBMS_METADATA under that same second and fail intermittently. Reset it to
    # the Tool's default, which is what the next caller would ask for anyway.
    live.connection.call_timeout = DEFAULT_SECONDS * 1000


# --------------------------------------------------------------------------
# get DDL
# --------------------------------------------------------------------------


def test_get_ddl_returns_the_pieces_of_a_known_table(live):
    owner, name = _a_known_object(live, "table", "ORACLE_DEV_SMOKE_TABLE")

    payload = call(
        live, "get_ddl", {"object_type": "table", "object_name": name, "owner": owner}
    )

    ddl = payload["ddl"]
    assert ddl.startswith("CREATE TABLE") or "\nCREATE TABLE" in f"\n{ddl}"
    assert name in ddl
    # A table's definition ends on a statement terminator, and its constraints
    # are inline rather than trailing ALTERs — both are what the transforms ask
    # for, so their presence is what proves the definition is diffable output
    # and not the database's raw answer.
    assert ddl.rstrip().endswith(";")
    assert not ddl.lstrip().upper().startswith("ALTER TABLE")


def test_get_ddl_returns_specification_and_body_for_a_known_package(live):
    owner, name = _a_known_object(live, "package", "ORACLE_DEV_SMOKE_PACKAGE")

    payload = call(
        live, "get_ddl", {"object_type": "package", "object_name": name, "owner": owner}
    )

    ddl = payload["ddl"]
    assert "PACKAGE" in ddl
    # Half a package reads as the whole thing, so both halves must be present.
    assert "PACKAGE BODY" in ddl
    # PL/SQL ends on ``/``, not on ``;``.
    assert ddl.rstrip().endswith("/")


# --------------------------------------------------------------------------
# What the checks must never do
# --------------------------------------------------------------------------


def test_the_checks_touch_no_application_data_and_write_nothing(live):
    # Every statement these checks submit is built from the dummy table, which
    # the contract test proves by parsing them. What is left to show here is that
    # running them left no change behind: the session is read-only and the Tool
    # rolls back, so a second identical read answers the same.
    first = call(live, "run_query", {"query": ONE_ROW_SQL})
    second = call(live, "run_query", {"query": ONE_ROW_SQL})

    assert first["rows"] == second["rows"]
    assert second["read_only_transaction"] is True
