"""The real process over real stdio, driven as an MCP client would.

This is the ticket's "a Tool call round-trips from an MCP client to a result"
line. The database is the stand-in, so no Oracle client library is needed, but
everything above it — process launch, handshake, transport, result decoding —
is genuine.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).parent
SRC = HERE.parent / "src"


def _params():
    return StdioServerParameters(
        command=sys.executable,
        args=[str(HERE / "stdio_launcher.py")],
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), str(HERE)])},
    )


def _run(scenario):
    return asyncio.run(scenario())


def test_a_client_sees_the_tool_and_gets_its_result():
    async def scenario():
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = [tool.name for tool in listed.tools]
                result = await session.call_tool("list_objects", {})
                return names, result

    names, result = _run(scenario)

    assert names == ["list_objects", "run_query", "get_ddl"]
    assert result.is_error is False
    payload = result.structured_content
    assert len(payload["objects"]) == 5
    assert payload["truncated"] is False


def test_a_client_sees_the_filters_take_effect():
    async def scenario():
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool("list_objects", {"object_type": "package body"})

    result = _run(scenario)

    payload = result.structured_content
    assert [(row["name"], row["type"]) for row in payload["objects"]] == [
        ("PKG_TICKETS", "PACKAGE BODY")
    ]


def test_a_refusal_reaches_the_client_with_its_reason_over_real_stdio():
    """The whole point of the Guard: Claude reads why, and rewrites the query."""

    async def scenario():
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool("run_query", {"query": "DELETE FROM tickets"})

    result = _run(scenario)

    assert result.is_error is True
    text = " ".join(block.text for block in result.content if hasattr(block, "text"))
    # The SDK prefixes the Tool name. What matters is that the Guard's own words
    # survive and say what to change, rather than a bare "Error executing tool".
    assert "DELETE" in text
    assert "SELECT or WITH" in text


def test_ddl_for_a_package_comes_back_whole_over_real_stdio():
    async def scenario():
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(
                    "get_ddl", {"object_type": "package", "object_name": "PKG_TICKETS"}
                )

    result = _run(scenario)

    assert result.is_error is False
    text = result.structured_content["ddl"]
    assert "PACKAGE" in text
    assert "PACKAGE BODY" in text
    # A package is PL/SQL, so the script terminator is ``/``.
    assert text.rstrip().endswith("/")


def test_a_missing_object_reaches_the_client_with_its_reason_over_real_stdio():
    async def scenario():
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(
                    "get_ddl", {"object_type": "table", "object_name": "NOPE"}
                )

    result = _run(scenario)

    assert result.is_error is True
    text = " ".join(block.text for block in result.content if hasattr(block, "text"))
    assert "NOPE" in text
    assert "list_objects" in text
