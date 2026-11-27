"""Server-level behaviour: the startup warning and one database per instance."""

from __future__ import annotations

import asyncio

from oracle_dev_mcp.server import WARNING_NOT_READ_ONLY, build_server

from fake_database import FakeConnection, sample_objects


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def test_startup_warns_that_the_account_is_not_verified_read_only():
    warnings: list[str] = []
    build_server(connect=lambda: FakeConnection(), warn=warnings.append)

    assert warnings == [WARNING_NOT_READ_ONLY]
    assert "not verified read-only" in warnings[0]


def test_connection_is_made_once_for_many_calls():
    connections: list[FakeConnection] = []

    def connect():
        connection = FakeConnection(sample_objects())
        connections.append(connection)
        return connection

    server = build_server(connect=connect, warn=lambda _: None)

    call(server, "list_objects", {})
    call(server, "list_objects", {})
    call(server, "list_objects", {"owner": "PKP"})

    assert len(connections) == 1


def test_the_tools_offered_are_the_ones_built_so_far():
    server = build_server(connect=lambda: FakeConnection(), warn=lambda _: None)

    names = [tool.name for tool in asyncio.run(server.list_tools())]

    assert names == ["list_objects", "run_query", "get_ddl"]
