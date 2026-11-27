# 01: Walking skeleton — list Objects through a running server

**What to build:** A working `oracle-dev` MCP server in the ticket workspace: it starts over standard input/output, takes its entire configuration from environment variables (account, password, connect descriptor, client library location), connects in Thick mode with the 19c client library, and warns at startup that the connected account is not verified read-only. Once running, the `list Objects` Tool answers: which Objects the connected account can see, filtered by owner, Object type and name pattern, each row showing owner, name, type, validity status and last definition change, capped and flagged when truncated. When the client library is missing, the bitness does not match, or the database is unreachable, the server fails at startup with a plain-language message naming the problem. Tests call the Tool exactly as an MCP client would, against a recording stand-in for the database, and also assert the startup failure messages.

**Blocked by:** None (can start immediately)

## The decisions this must honour

- **One MCP server**, named `oracle-dev`, speaking to Claude Code over standard input/output, written in Python with the official MCP SDK and the Oracle driver in **Thick mode**. Thin mode cannot reach Oracle 11g (it stops at 12.1) and the 21c client library also drops it, so the **19c client library** is required.
- **Exactly three Tools** exist in this server overall: list Objects, run query, get DDL. There is deliberately no describe-table Tool — column metadata is obtained by querying the data dictionary through the query Tool.
- **Configuration is entirely environment variables**: account, password, connect descriptor (SID or service name), and client library location. Nothing secret is read from a file. One database per server instance; another environment later means another registered instance, never a code change.
- **list Objects inputs**: owner, Object type, name pattern, limit. **Output per row**: owner, name, type, validity status, last definition change. The set is what the connected account can see, so no administrator privilege is needed. The result is capped and flagged when truncated.
- **Object type** covers table, view, package, package body, procedure, function, trigger, sequence, index, synonym and type.
- **Registration** is at project scope for the ticket workspace; the registration file names only environment variable names, never values. Server code lives outside the ticket workspace (agreed location `D:\Tools\oracle-mcp-dev`). Claude Code's permission settings allow only this server's three Tools.
- **Startup warning**: while the connected account is the Dev Account (not verified read-only), the server says so at startup.

**Status:** resolved
**Triage:** ready-for-agent → shipped

- [x] The server starts, connects, and a Tool call round-trips from an MCP client to a result
- [x] Configuration comes from environment variables only; no secret is read from a file
- [x] Registration exists for the ticket workspace at project scope, is expressed in environment variable names, and Claude Code's permission settings allow only the three Tools of this server
- [x] Server code lives outside the ticket workspace
- [x] Startup emits a warning that the account is not verified read-only
- [x] `list Objects` returns only Objects visible to the connected account, with no administrator privilege required
- [x] Filtering by owner, by Object type (including package body), and by name pattern each work, and combine
- [x] Each row carries owner, name, type, validity status and last definition change
- [x] The list is capped and says so when truncated
- [x] A missing client library, a 32/64-bit mismatch, and an unreachable database each fail at startup with a plain-language message that names the cause
- [x] The connection target is a single database per server instance, so one process never serves two
- [x] Tests assert only what a caller receives and whether the stand-in database was contacted

## Comments

**2026-11-26 — implemented.**

Code at `D:\Tools\oracle-mcp-dev`; venv at `D:\Tools\oracle-mcp-dev\.venv`.

Files: `config.py` (env-only settings), `connection.py` (Thick mode + plain-language
startup failures), `catalog.py` (ALL_OBJECTS listing), `models.py` (`ObjectRow`,
`ListObjectsResult`), `server.py` (`build_server(connect, warn)`), `__main__.py`.
Tests: `test_list_objects.py`, `test_startup_failures.py`, `test_server.py`,
`test_stdio_startup.py`, `test_mcp_client_roundtrip.py` (real process over real
stdio, stand-in database), plus `fake_database.py` and `stdio_launcher.py`.
24 tests pass, mypy clean.

Registration: `D:\tools\.mcp.json` (env var names only) and
`D:\tools\.claude\settings.json` (allows only the three Tool names; run_query and
get_ddl are pre-allowed for tickets 03 and 06).

Notes for the next ticket: the `mcp` SDK here is 2.x — `FastMCP` is gone, use
`mcp.server.mcpserver.MCPServer`; `call_tool` is async and the payload attribute is
`structured_content`; a Tool needs a pydantic return annotation for structured output.
The `build_server(connect, warn)` seam is where the Audit Log (02) and the Guard
(04/05) attach.

**Live smoke tests (ticket 08) not yet run** — no Oracle client library or database
reachable in this environment.

