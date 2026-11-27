"""Tests for the first ticket: a walking skeleton that lists Objects.

Everything here goes through the Tool call seam: a tool name and arguments in,
a result out, and the stand-in database's record of whether it was contacted.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from oracle_dev_mcp.server import build_server

from fake_database import FakeConnection, sample_objects


def call(server, name, arguments):
    """Call a Tool exactly as an MCP client would."""
    return asyncio.run(server.call_tool(name, arguments))


def unwrap(result):
    """Pull the structured payload out of a CallToolResult."""
    return result.structured_content


def server_over(connection):
    return build_server(connect=lambda: connection)


def test_lists_objects_visible_to_the_account():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {}))

    names = {(row["name"], row["type"]) for row in payload["objects"]}
    assert names == {
        ("TICKETS", "TABLE"),
        ("PKG_TICKETS", "PACKAGE"),
        ("PKG_TICKETS", "PACKAGE BODY"),
        ("V_TICKET_SUMMARY", "VIEW"),
        ("EMPLOYEES", "TABLE"),
    }
    assert payload["truncated"] is False


def test_each_row_carries_owner_name_type_status_and_last_change():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"name_pattern": "PKG_TICKETS"}))

    body = {row["type"]: row for row in payload["objects"]}
    assert body["PACKAGE"] == {
        "owner": "PKP",
        "name": "PKG_TICKETS",
        "type": "PACKAGE",
        "status": "INVALID",
        "last_ddl_time": "2026-05-20T14:02:11",
    }
    assert body["PACKAGE BODY"]["status"] == "VALID"


def test_filters_by_owner():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"owner": "hr"}))

    assert [row["name"] for row in payload["objects"]] == ["EMPLOYEES"]


def test_filters_by_object_type_including_package_body():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"object_type": "package body"}))

    assert [(row["name"], row["type"]) for row in payload["objects"]] == [
        ("PKG_TICKETS", "PACKAGE BODY")
    ]


def test_filters_by_name_pattern():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"name_pattern": "V_TICKET%"}))

    assert [row["name"] for row in payload["objects"]] == ["V_TICKET_SUMMARY"]


def test_filters_combine():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(
        call(server, "list_objects", {"owner": "PKP", "object_type": "TABLE", "name_pattern": "TICK%"})
    )

    assert [row["name"] for row in payload["objects"]] == ["TICKETS"]


def test_list_is_capped_and_says_so_when_truncated():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"limit": 2}))

    assert len(payload["objects"]) == 2
    assert payload["truncated"] is True


def test_list_is_not_truncated_when_it_fits():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"limit": 50}))

    assert len(payload["objects"]) == 5
    assert payload["truncated"] is False


def test_the_database_is_told_to_stop_producing_rows():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    call(server, "list_objects", {"limit": 2})

    _sql, params = connection.contacts[0]
    assert params["row_cap"] == 3


def test_an_unknown_object_type_returns_nothing_without_contacting_the_database():
    connection = FakeConnection(sample_objects())
    server = server_over(connection)

    payload = unwrap(call(server, "list_objects", {"object_type": "not a real type"}))

    assert payload == {"objects": [], "truncated": False}
    assert connection.contacts == []


def test_an_object_without_a_status_is_still_listed():
    objects = [
        {
            "owner": "PKP",
            "name": "SEQ_TICKET_ID",
            "type": "SEQUENCE",
            "status": None,
            "last_ddl_time": datetime(2026, 2, 2, 10, 0, 0),
        }
    ]
    server = server_over(FakeConnection(objects))

    payload = unwrap(call(server, "list_objects", {}))

    assert payload["objects"][0]["status"] is None
    assert payload["objects"][0]["name"] == "SEQ_TICKET_ID"
