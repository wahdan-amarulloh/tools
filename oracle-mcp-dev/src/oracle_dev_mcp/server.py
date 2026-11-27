"""The oracle-dev MCP server.

Three Tools exist in this server overall, and nothing else: list Objects,
run query, get DDL.
"""

from __future__ import annotations

import threading
from typing import Callable

from mcp.server.mcpserver import MCPServer

from .audit import AuditLog, audit_tool, explained_tool, warning_to_stderr
from .catalog import DEFAULT_LIMIT, list_objects
from .ddl import DdlUnavailable, get_ddl
from .guard import guard_refusal, guard_tool
from .models import DdlResult, ListObjectsResult, QueryResult
from .query import DEFAULT_ROWS, DEFAULT_SECONDS, run_query

SERVER_NAME = "oracle-dev"

WARNING_NOT_READ_ONLY = (
    "WARNING: the connected Dev Account is not verified read-only and can write. "
    "The Guard is the only barrier until a Read-only Account is provided."
)


def build_server(
    connect: Callable[[], object],
    warn: Callable[[str], None] | None = None,
    audit: AuditLog | None = None,
) -> MCPServer:
    """Build the server over a connection factory.

    Args:
        connect: called once, when the first Tool is invoked; returns the single
            connection to the Dev Database. Tests pass a stand-in here.
        warn: receives the startup warning that the account is not verified
            read-only. Defaults to writing it to standard error.
        audit: the Audit Log every Tool call appends to. Defaults to the log
            under the user's local application data.
    """
    log = audit if audit is not None else AuditLog(warn=warn)
    emit_warning = warn if warn is not None else warning_to_stderr
    emit_warning(WARNING_NOT_READ_ONLY)

    connection: list[object] = []
    # One Oracle connection per process, and a sync Oracle connection is not
    # safe to use from two threads at once; MCP dispatches sync Tools off-thread.
    lock = threading.Lock()

    def database():
        if not connection:
            connection.append(connect())
        return connection[0]

    server = MCPServer(SERVER_NAME)

    def list_objects_tool(
        owner: str | None = None,
        object_type: str | None = None,
        name_pattern: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> ListObjectsResult:
        """List the Objects the connected account can see in the Dev Database.

        Args:
            owner: restrict to one schema, for example 'PKP'. Defaults to every
                schema the account can see.
            object_type: table, view, package, package body, procedure, function,
                trigger, sequence, index, synonym or type.
            name_pattern: Oracle LIKE pattern over the Object name, for example
                'PKG_TICK%'.
            limit: how many Objects to return at most (default 200, ceiling 1000).
                A longer list is cut and the result says it was truncated.
        """
        with lock:
            return list_objects(
                database(),
                owner=owner,
                object_type=object_type,
                name_pattern=name_pattern,
                limit=limit,
            )

    server.add_tool(
        audit_tool(log, "list_objects", list_objects_tool),
        name="list_objects",
        structured_output=True,
    )

    def run_query_tool(
        query: str,
        row_limit: int = DEFAULT_ROWS,
        time_limit: int = DEFAULT_SECONDS,
    ) -> QueryResult:
        """Run one read-only query against the Dev Database.

        Args:
            query: a single SELECT or WITH statement. Anything that writes is
                refused before it reaches the database.
            row_limit: how many rows to return at most (default 100, ceiling
                1000). A larger request is clamped. A longer result is cut and
                the result says the row limit was the reason.
            time_limit: how many seconds to allow (default 30, ceiling 60). A
                larger request is clamped. A query stopped by this limit returns
                what it fetched and says the time limit was the reason.
        """
        # Decided before the lock, because a refusal never needs the database and
        # so must not queue behind a query that is still running.
        refusal = guard_refusal(query)
        if refusal is not None:
            raise refusal
        with lock:
            return run_query(
                database(),
                query=query,
                row_limit=row_limit,
                time_limit=time_limit,
            )

    server.add_tool(
        guard_tool(log, "run_query", run_query_tool),
        name="run_query",
        structured_output=True,
    )

    def get_ddl_tool(
        object_type: str,
        object_name: str,
        owner: str | None = None,
        include_dependents: bool = True,
        include_grants: bool = False,
    ) -> DdlResult:
        """Get one Object's current definition from the Dev Database, as text.

        Args:
            object_type: table, view, package, package body, procedure, function,
                trigger, sequence, index, synonym or type.
            object_name: the Object's name, as it appears in list_objects.
            owner: the schema that owns it. Defaults to the connected account's own
                schema, not to CURRENT_SCHEMA.
            include_dependents: for a table, include its indexes and comments
                (default true). Ignored for other Object types.
            include_grants: include the grants on the Object (default false), so
                that ordinary output stays clean.
        """
        with lock:
            return get_ddl(
                database(),
                object_type=object_type,
                name=object_name,
                owner=owner,
                include_dependents=include_dependents,
                include_grants=include_grants,
            )

    server.add_tool(
        explained_tool(log, "get_ddl", get_ddl_tool, DdlUnavailable),
        name="get_ddl",
        structured_output=True,
    )
    return server
