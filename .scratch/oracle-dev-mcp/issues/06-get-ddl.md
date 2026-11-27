# 06: get DDL

**What to build:** One call returns the current definition of an Object in the Dev Database as text and nothing else — the Tool never writes into the workspace. A table returns its DDL with constraints inline, together with its Dependents (indexes and comments) by default; grants appear only when the caller asks for them. A package or type returns its specification and its body together, so Claude never sees half of it; every other Object type returns its own DDL. Output is pretty printed, ends with a statement terminator, and drops storage and segment clauses, so it diffs cleanly against DDL pulled from production. Owner defaults to the connected account.

**Blocked by:** 01 (walking skeleton — list Objects through a running server)

## The decisions this must honour

- **Inputs**: Object type, Object name, owner (defaults to the connected account), include-Dependents flag, include-grants flag.
- Uses the **database's metadata facility** with: pretty printing on, statement terminator on, storage clauses off, segment attributes off, constraints inline.
- **Tables** return the table plus its **Dependents** (indexes and comments) by default; **grants only when the flag is set**.
- **Packages and types** return **specification and body together**, so Claude never sees half of them. All other Object types return their own DDL.
- Returns **text only**; the Tool never writes files — the developer decides where output is saved.
- Dependents here means the indexes and comments belonging to a table.

**Status:** resolved

- [x] DDL for an Object is returned as text, and the Tool writes no file
- [x] Owner defaults to the connected account and can be overridden
- [x] A table's DDL includes its constraints
- [x] A table's Dependents (indexes and comments) are included by default
- [x] Grants are included only when requested
- [x] A package returns specification and body together
- [x] A type returns specification and body together
- [x] Any other Object type returns its own DDL
- [x] Output is pretty printed, ends with a statement terminator, and contains no storage or segment clauses
- [x] An unknown Object, or one the account cannot see, fails with a message Claude can act on
- [x] Tests cover a table with and without grants, a package, a simple Object type, and the text-only guarantee

## Comments

Implemented in `src/oracle_dev_mcp/ddl.py`, exposed as the `get_ddl` Tool, with
`tests/test_get_ddl.py` (29 tests) plus two stdio round-trip tests.

Notes from implementation and review:

- **Terminator is chosen per Object type, not assumed.** SQL ends on `;`;
  PL/SQL (package, package body, type body, procedure, function, trigger) ends
  on `/`, which is what a script needs to run it. A package's own `SQLTERMINATOR`
  output is stripped and replaced so the text carries exactly one terminator.
- **A plain `TYPE ... AS OBJECT` ends on `;`,** because that statement is SQL.
  Only `TYPE BODY` is PL/SQL. Useful to know if a diff ever looks odd.
- **Dependents are fetched only for tables,** matching the ticket's definition
  ("the indexes and comments belonging to a table"). Asking the dictionary for a
  view's indexes is a question whose only honest answer is a refusal, so it is
  never asked.
- **A missing Dependent is not a missing Object.** `GET_DEPENDENT_DDL` raises
  ORA-31603 for a table with no index and for an Object with no grants; that is
  caught, and the table comes back without that section.
- **Owner defaults to the connected account's own schema** (`SESSION_USER`), not
  `CURRENT_SCHEMA`. An `ALTER SESSION SET CURRENT_SCHEMA` would otherwise make the
  default point somewhere the account never connected as.
- **A package whose body is missing fails rather than returning half.** Half a
  package reads as the whole thing, which is worse than an error. A plain type
  with no body is normal and returns just its specification.
- **Quoted identifiers are honoured.** `"MixedCase"` is looked up as written;
  unquoted names are upper-cased like the dictionary stores them.
- **CLOB is read whole.** The real driver returns the definition as a LOB, not a
  string.
- The shared "record the call, then translate the reason" wrapper now lives once,
  in `audit.explained_tool`, and both the Guard and this Tool use it.
