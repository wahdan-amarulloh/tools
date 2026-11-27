# 03: run query — accepted reads, limits and result shape

**What to build:** Claude asks a question of the Dev Database and gets a compact, predictable answer. A query starting with SELECT or WITH runs in a read-only transaction that is always rolled back, and returns ordered column names plus rows as arrays of values, a row count, whether it was truncated and why, and the elapsed milliseconds. Dates come back as ISO text; large text and binary values are shortened so one wide row cannot consume the conversation. The row limit defaults to 100 and the time limit to 30 seconds; a caller may ask for more, but requests above 1,000 rows or 60 seconds are clamped rather than honoured. Whichever limit is reached first ends the query and is named as the truncation reason, with a time-limited query still returning what it fetched. Oracle errors are returned with the error code and message exactly as the database reported them, never with connection details or credentials.

**Blocked by:** 01 (walking skeleton — list Objects through a running server)

## The decisions this must honour

- **Inputs**: the query text, an optional row limit, an optional time limit. Defaults **100 rows** and **30 seconds**; requested values are **clamped** to a ceiling of **1,000 rows** and **60 seconds** rather than honoured, so the limits cannot be argued away.
- **Oracle 11g has no row-limiting clause.** The row limit is applied client-side while fetching, with the database also told to stop producing rows; the time limit uses the driver's per-call timeout.
- Whichever limit is reached first ends the query. The result carries a **truncated flag** and **which limit was hit** (row limit, time limit, or none — stated explicitly, not omitted).
- A time-limited query **returns what it fetched so far** with the reason stated.
- **Output shape**: ordered column names; rows as arrays of values; row count; truncated flag; truncation reason; elapsed milliseconds. **Dates as ISO text.**
- **Large text and binary values are shortened** (default 4,000 characters) so one wide row cannot consume the conversation.
- **Every accepted query runs in a read-only transaction and is always rolled back** — a second barrier behind the Guard.
- **Errors**: the Oracle error code and message verbatim so Claude can fix its own SQL; never connection strings, connection details or credentials.
- The Guard (tickets 04 and 05) gates this Tool, but is built separately; here, assume the query reaching the database has already passed it.

**Status:** resolved
**Triage:** ready-for-agent → shipped

- [x] A SELECT returns column names in order and rows as arrays of values
- [x] A query beginning with WITH is accepted as well as SELECT
- [x] Defaults are 100 rows and 30 seconds; a caller can request more; a request above 1,000 rows or 60 seconds is clamped and the clamped value is what applies
- [x] Hitting the row limit truncates the result and says the row limit was the reason
- [x] Hitting the time limit stops the query, returns what was fetched so far, and says the time limit was the reason
- [x] A result that was not truncated says so explicitly rather than omitting the flag
- [x] Dates are returned as ISO text
- [x] Oversized text and binary values are shortened
- [x] Every accepted query runs in a read-only transaction and is rolled back afterwards
- [x] An Oracle error comes back with its code and message verbatim, and no result contains a connection string or credential
- [x] The result carries its elapsed milliseconds
- [x] Tests cover each limit, the clamping, the result shape, date formatting, value shortening and verbatim error pass-through against the stand-in database

## Comments

**2026-11-26 — implemented.**

New `src/oracle_dev_mcp/query.py`: `run_query(connection, query=, row_limit=,
time_limit=)`, `clamp_rows`, `clamp_seconds`, `shorten`, `convert`. New models
`OracleError` and `QueryResult` in `models.py`. `server.py` gained the `run_query`
Tool, audited like `list_objects`. `fake_database.py` now answers a scripted
SELECT, can raise an ORA- error, and can stop producing rows.

**Row limit — design changed from the plan.** The first cut wrapped the caller's
SQL in `SELECT * FROM (<query>) WHERE ROWNUM <= :row_cap`. That rewrites SQL the
caller wrote and breaks real queries: duplicate column names collapse in an
inline view, and a query ending in `ORDER BY` is not valid inside one on 11g. The
bound now goes where the driver already has one — `cursor.prefetchrows` and
`cursor.arraysize` are set to `cap + 1`, so the driver stops asking the database
for more and closing the cursor cancels the rest. The caller's SQL reaches the
database **byte for byte**. Truncation is still detected by requesting one row
past the cap.

**Read-only transaction is reported, not assumed.** `_start_read_only` returns
whether `SET TRANSACTION READ ONLY` took effect; `QueryResult.read_only_transaction`
carries it. If the account may not ask, the query still runs (the Guard already
refused anything that writes) but the result says the Guard was the only barrier.

`call_timeout` is set on the **connection** (where the real driver keeps it) and
on the cursor (so a stand-in need not mirror that), in milliseconds.

Tests: `tests/test_run_query.py`, 20 cases. 56 tests pass, mypy clean.
`test_only_one_tool_is_offered_so_far` and the round-trip test were updated to
expect two Tools; the audit refusal test now uses its own Tool name so it no
longer collides with the real `run_query`.

Notes for ticket 04/05: the Guard is not wired here — `run_query` assumes the query
already passed it, exactly as the ticket says. `ToolRefused` lives in `audit.py`
and is the natural thing for the Guard to raise.
