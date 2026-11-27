# 02: Audit Log for every Tool call

**What to build:** Every Tool call — the ones that succeed and the ones refused — appends one JSON record per line to an append-only log kept in the user's local application data, outside any repository. Each record carries the time, the Tool, the SQL or parameters, the row count, the duration, the outcome, and the refusal reason when refused. The data returned by a query never appears in the log, so the log is a record of what Claude did and not a copy of the Dev Database. A reviewer can reconstruct a session from it. Tests assert the record for a successful call and for a refused one, and that no result values are present.

**Blocked by:** 01 (walking skeleton — list Objects through a running server)

## The decisions this must honour

- The log is **append-only, one JSON record per line**, kept in the user's local application data — agreed location `%LOCALAPPDATA%\oracle-mcp-dev\audit.jsonl` — outside any repository, so it is never committed.
- Each record: time, Tool, SQL or parameters, row count, duration, outcome, and the Guard's refusal reason when the call was refused.
- **Result data is never recorded.** The log is a record of what Claude did, not a copy of the Dev Database.
- Refused calls are recorded too, so attempted misuse is visible to a reviewer.

**Status:** resolved
**Triage:** ready-for-agent → shipped

- [x] Every Tool call produces exactly one record, including calls that are refused
- [x] Each record holds time, Tool, SQL or parameters, row count, duration and outcome
- [x] A refused call's record includes its refusal reason
- [x] No result data ever appears in a record
- [x] The log lives under the user's local application data, outside any repository, and is never written into the workspace
- [x] The log is append-only: an existing record is never rewritten
- [x] Tests cover a successful call, a refused call, and a call producing rows, asserting the log contents in each case

## Comments

**2026-11-26 — implemented.**

New `src/oracle_dev_mcp/audit.py`: `AuditLog` (append-only JSONL, `path` injectable,
default `%LOCALAPPDATA%\oracle-mcp-dev\audit.jsonl` via `default_path()`),
`audit_tool(audit, name, fn)` wrapper at the Tool seam, `ToolRefused` carrying a
reason, and `row_count_of` inferring the count from the payload (`row_count`,
`objects`, or `rows` — so `run_query` works unmodified when it lands).
`build_server(connect, warn, audit)` gained the `audit` parameter; `list_objects`
is wrapped. `__main__` builds the log at `default_path()`.

A logging fault (OSError) warns on stderr and never fails the Tool call. Defaults
equal to the parameter default are dropped from the recorded `parameters`, so the
record shows what the caller actually asked for.

Tests: `tests/test_audit_log.py`, 12 cases — success, refused (reason + zero
database contact), error, append-only, one line per call, no result data, default
location, directory creation. `tests/conftest.py` gained an autouse fixture
pointing `LOCALAPPDATA` at `tmp_path` so no test writes to the developer's real
log. 36 tests pass, mypy clean.

Notes for later tickets: the MCP SDK re-wraps any exception a Tool raises
(`UnexpectedToolError`), so a test asserting the exception type at the client
seam must expect the SDK's type; the log is where the refusal reason is asserted.
`ToolRefused` currently lives in `audit.py` but is raised by the Guard (05) —
consider moving it beside the Guard and re-exporting.
