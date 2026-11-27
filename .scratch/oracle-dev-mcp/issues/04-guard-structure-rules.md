# 04: Guard — structure and lifecycle rules

**What to build:** A submitted query that is not a single statement beginning with SELECT or WITH is refused, with a clear reason, before the database is contacted at all. Removing comments first means a comment before the statement does not fool the check; a statement separator in the middle is refused so a harmless first statement cannot smuggle a second; SELECT ... FOR UPDATE is refused so Claude cannot lock rows. Optimizer hints are allowed and must not cause a refusal. A refusal returns the reason so Claude can rewrite its query instead of retrying blindly, and the recording stand-in for the database sees zero contact in every refusal case.

**Blocked by:** 03 (run query — accepted reads, limits and result shape)

## The Guard rules this ticket implements

The Guard applies to submitted queries and is evaluated **before any database contact**. This ticket covers rules 1, 2 and 5:

1. **Exactly one statement**, and after removing comments it must begin with `SELECT` or `WITH`; no statement separator in the middle. Optimizer hints are allowed.
2. `FOR UPDATE` is refused, so Claude cannot lock rows in the Dev Database.
5. Every accepted query runs in a **read-only transaction that is always rolled back**.

Rules 3 and 4 (blocked keywords, and DBMS_/UTL_ references) belong to ticket 05 on the same pipeline.

A refusal returns the reason and **never reaches the database**.

**Status:** resolved
**Triage:** ready-for-agent → shipped

- [x] A query that is not a single statement is refused
- [x] A statement not beginning with SELECT or WITH is refused, with leading comments removed first
- [x] A separator in the middle of a submission is refused
- [x] SELECT ... FOR UPDATE is refused
- [x] An optimizer hint does not cause a refusal
- [x] A refusal states why it was refused, in terms Claude can act on
- [x] In every refusal case the stand-in database records zero contact
- [x] Tests cover each rule above, including the comment-before-statement and hint cases

**Note:** This ticket and 05 form one pipeline; 05 adds the keyword and built-in-package rules on the same seam. Write the first test through the Tool call seam as this ticket's opening move.

## Comments

**2026-11-26 — implemented.**

New `src/oracle_dev_mcp/guard.py`. `guard_refusal(query)` returns a
`ToolRefused` or `None`; `strip_comments` and `code_only` share one scanner
(`_scan`) that is aware of `--` and `/* */` comments, `'...'` literals with
doubled quotes, `"..."` identifiers, and Oracle alternative quoting
(`q'[...]'`, `NQ'[...]'`). A blocked construct inside any quoted run is text, not
SQL, which is what keeps hints and literals from causing false refusals.

**The refusal reason has to survive the MCP layer.** The SDK replaces any
unexpected exception with `Error executing tool <name>`, which would drop the
reason and leave Claude retrying blindly. `guard_tool(audit, name, function)`
composes the audited wrapper inside `_refusal_reaches_the_caller`, so the Tool
raises, the Audit Log records the refusal, and only then does the reason become
the `ToolError` the client sees. The composition order is load-bearing and stated
in the docstring.

**Rule 5 was already delivered by ticket 03** and is covered by `query.py`; this
ticket adds a test through the Guard's seam asserting an accepted query is still
read-only and rolled back, but its implementation lives there.

**Two real bypasses were found in review and fixed, each with a regression test:**
`NQ'[it's]'` was read as an identifier plus a plain literal, so the apostrophe in
`O'Brien` closed the run early and `; DROP TABLE ...` afterwards was accepted and
executed; and a `--` comment ending at a lone `\r` swallowed the following `;`,
treating a live second statement as comment text. A comment-only submission now
says so rather than calling the submission empty.

Tests: `tests/test_guard.py`, 26 cases; plus one refusal round-trip through real
stdio in `tests/test_mcp_client_roundtrip.py`. 83 tests pass, mypy clean.

Notes for ticket 05: the same `_scan`/`code_only` seam is what rule 3 needs —
match blocked keywords against `code_only(query)` so literals and comments cannot
cause a false refusal — and rule 4's `DBMS_`/`UTL_` check belongs there too, not
in `strip_comments`.
