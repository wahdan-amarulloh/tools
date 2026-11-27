# 05: Guard — blocked keywords and built-in package references

**What to build:** Disguised statements are caught. Write and structure-changing keywords — INSERT, UPDATE, DELETE, MERGE, DROP, ALTER, CREATE, TRUNCATE, GRANT, COMMIT, CALL, BEGIN, DECLARE, EXECUTE — are refused wherever they appear outside text literals, while the same words inside a string literal or a comment do not cause a false refusal. References to the database's built-in DBMS_ and UTL_ packages are refused in submitted queries, so side-effecting built-ins cannot be reached through a SELECT; this applies to submitted queries only and does not restrict the DDL Tool's own use of the metadata facility. Each refusal names the rule that caught it and never reaches the database.

**Blocked by:** 04 (Guard — structure and lifecycle rules)

## The Guard rules this ticket implements

Continues the same before-any-database-contact pipeline as ticket 04. This ticket covers rules 3 and 4:

3. **Write and structure-changing keywords are refused wherever they appear outside text literals**: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `COMMIT`, `CALL`, `BEGIN`, `DECLARE`, `EXECUTE`. The same words inside a string literal or a comment must **not** cause a false refusal.
4. **References to the built-in `DBMS_` and `UTL_` packages are refused in submitted queries**, so side-effecting built-ins cannot be reached through a SELECT. This applies to submitted queries only: the DDL Tool uses the database's metadata facility internally and is not affected.

A refusal returns the reason and **never reaches the database**.

**Status:** resolved
**Triage:** ready-for-agent → shipped

- [x] Each blocked keyword is refused when it appears outside a text literal
- [x] A blocked keyword inside a text literal does not cause a refusal
- [x] A blocked keyword inside a comment does not cause a refusal
- [x] A DBMS_ or UTL_ reference in a submitted query is refused
- [x] The DDL Tool is unaffected by the built-in-package rule
- [x] Each refusal names the rule that caught it
- [x] In every refusal case the stand-in database records zero contact
- [x] Tests cover every keyword individually, the literal and comment false-refusal cases, and the DBMS_/UTL_ cases

## Comments

**2026-11-26 — implemented.**

Rules 3 and 4 added to `guard_refusal` in `src/oracle_dev_mcp/guard.py`, after
the existing structure rules and on the same before-contact pipeline.

**Rule 3 matches `code_only(query)`**, the blanked form ticket 04 left for it, so
a keyword inside a literal, comment, or double-quoted identifier is text and
causes no false refusal. Two decisions beyond the bare word list:

- **Whole words only.** `created_at`, `updated_by`, `delete_flag` appear in
  ordinary reads constantly; a substring match would refuse them, so the keyword
  is wrapped in word boundaries.
- **It also closes the CTE hole.** `WITH gone AS (DELETE FROM t RETURNING id)
  SELECT * FROM gone` begins with WITH, so the rule-1 prefix check accepts it.
  A word-level keyword scan inside the whole statement refuses it, which is why
  the check reads the body rather than only the first word.

**Rule 4 requires a member access, not just the prefix.** Matching the bare
prefix would refuse any table or column merely *named* `UTL_…`; the rule is
about reaching the package, so the pattern needs the dot:
`DBMS_XMLGEN.GETXML`, `SYS.DBMS_RANDOM.VALUE`, `UTL_HTTP.REQUEST`. A dotted
quoted spelling is caught too — Oracle resolves `"DBMS_XMLGEN".GETXML` to the
same built-in — which needed a third scan mode: `code_and_names` keeps
double-quoted identifiers while still blanking text literals. `_scan` grew a
`keep_identifiers` flag rather than gaining a second walker.

**Scope: submitted queries only.** The rule lives in `guard_refusal`, which only
`run_query` calls; `list_objects` is not screened. A test asserts a listing
whose `name_pattern` is `DBMS_%` still reaches the database, so ticket 06's DDL
Tool cannot inherit the restriction.

Tests: 33 new cases in `tests/test_guard.py` — one per keyword for the refused
case, the literal case and the comment case (14 × 3), plus the CTE smuggling
case, name-shaped false refusals, quoted-identifier reference, lowercase DBMS,
builtin inside literal/comment/identifier, audit record naming the caught
package, and a no-false-refusal read.

**Bypass hunt after implementation.** The review subagent failed on an API error,
so the hunt was run directly against `guard_refusal` with 30 payloads covering
Oracle alternative quoting (`q'{...}'`, `q'(...)'`, `q'<...>'`, `q'X...X'`), the
`N`/`NQ` prefixes, hints containing keywords, `/* /* */` (Oracle block comments
do **not** nest, so the text after the first `*/` is code), a `--` comment ended
by a lone `\r`, `$$`-quoting, and keywords as quoted aliases. No bypass found. Four
gaps in the builtin pattern's whitespace handling were closed and pinned:
`DBMS_X . GETXML`, a newline before the dot, a tab before the dot, and
`DBMS_X/* c */.GETXML`. Seven of those cases became regression tests. 149 tests
pass, mypy clean.

**No commit was made: `D:\tools` and `D:\tools\oracle-mcp-dev` are both outside
any git repository** (`fatal: not a git repository`), so there is no branch to
commit to.

