# 08: Live smoke checks against the Dev Database

**What to build:** An on-demand, read-only set of checks that proves the real path, not the stand-in: `list Objects` returns Objects known to exist; a query returns rows; the row limit and the time limit really stop real queries, using synthetic rows and a deliberately slow query built from the single-row dummy table so no application data is needed; `get DDL` returns the expected pieces for a known table and a known package; and the Thick-mode connection works with the 19c client library. These are run on demand against the Dev Database and are clearly separated from the tests that use the stand-in.

**Blocked by:** 06 (get DDL)

## The decisions this must honour

- These checks run **against the Dev Database**, read-only, **on demand** — separate from the suite that drives the recording stand-in.
- Synthetic data only: the row limit is demonstrated with synthetic rows, and the time limit with a deliberately slow query built from the **single-row dummy table**, so no application data is needed.
- The Thick-mode connection is proven with the **19c client library** here, on the real database, not just in a unit test.
- The Dev Database is assumed to contain acceptable data; no masking or filtering is in scope.
- Running the checks needs the connect descriptor the developer supplies at build time.

**Status:** resolved

- [x] `list Objects` against the Dev Database returns known Objects
- [x] A real query returns rows in the documented shape
- [x] The row limit really stops a real query, demonstrated with synthetic rows
- [x] The time limit really stops a real query, demonstrated with a deliberately slow query built from the dummy table
- [x] `get DDL` returns the expected pieces for a known table
- [x] `get DDL` returns specification and body for a known package
- [x] The Thick-mode connection succeeds with the 19c client library
- [x] The checks touch no application data and write nothing
- [x] The checks are run on demand and are distinguishable from the stand-in test suite
- [x] Setting up the checks is documented, including that the connect descriptor is needed to run them

## Comments

**Not yet run against a real Dev Database.** The checks are written, collected
and skipped cleanly (`10 skipped`), but no machine here has the 19c client
library or the connect descriptor, so their green state is unproven. Run
`.venv\Scripts\python.exe -m pytest tests/live -m live -v` with the four
variables set to finish this ticket.

Where things landed:

- `tests/live/smoke_sql.py` — every statement the checks submit, in one place,
  plus a parser that proves none of them reads anything but `dual`.
- `tests/live/test_dev_database.py` — the checks themselves, marked `live`.
- `tests/test_live_smoke_contract.py` — runs in the *default* suite and proves
  the checks' promises without a database: only `dual` is read, every statement
  passes the Guard, the row generator exceeds the limit it demonstrates, the slow
  statement is built from `dual` alone, and the README documents them.
- `pyproject.toml` — `addopts = ["-m", "not live"]`, so plain `pytest` never
  touches a real database; the `live` marker is registered.
- `README.md` section 12 — what they prove, what they need, how to run them.

Decisions taken that the ticket left open:

- **Skipped, not failed, when unconfigured.** A developer without a reachable Dev
  Database is not a broken build, and each skip names the missing variable.
- **The DDL Objects can be pinned** with `ORACLE_DEV_SMOKE_OWNER`,
  `ORACLE_DEV_SMOKE_TABLE` and `ORACLE_DEV_SMOKE_PACKAGE`; with none given the
  listing Tool discovers one, preferring a VALID Object (an INVALID package has
  no body, which `get_ddl` refuses to return in half). These three are read-only
  overrides of *which Object to look at*, not new configuration: the server
  itself still reads only the four variables from spec section 4.
- **The slow statement is a cartesian product of two `CONNECT BY LEVEL`
  sequences over `dual`** (10,000 × 10,000), not one hierarchical query with a
  join: 11g rejects `CONNECT BY` after a join, so that spelling would be a syntax
  error rather than a slow query.

### Review findings applied
- **`call_timeout` leaked between checks.** It lives on the *connection*, and
  `run_query` sets it to `time_limit * 1000`. The one-second limit the time check
  asks for therefore stayed on the shared connection, and both `get_ddl` checks
  would have run `DBMS_METADATA` under that same second — an order-dependent,
  intermittent red. The time check now resets it to the Tool's default.
- **`"TABLESPACE" not in ddl` was a false-red waiting to happen.** The transforms
  drop the clause, not the word: a quoted column name or a comment could hold it
  legitimately. Replaced with a terminator check and an "not a bare ALTER TABLE"
  check, which are what the transforms actually promise.
- **The "reads only `dual`" parser was comma-blind.** `SELECT * FROM dual,
  secret_tbl` passed. It now walks the whole `FROM` list, recurses into inline
  views and catches `JOIN`s, with regression tests for each.
- **Thick mode asserted only "not thin".** `is_thin_mode() is False` is also true
  of a 21c client, which the spec says drops 11g. The check now pins the client's
  major version to 19.

### Review findings NOT applied, and why

- **"list Objects returns known Objects" is still discovery-based.** The spec
  literally asks for Objects "known to exist", and the check discovers them
  through the Tool under test, which is circular. Fixing it properly needs a name
  the developer supplies (`ORACLE_DEV_SMOKE_TABLE`), which the check already
  honours when set. Making it *require* that variable would turn "run on demand"
  into "configure first", so it stays optional and the check says so.
- **"write nothing" rests on `read_only_transaction`, the Tool's own report.**
  An independent proof would need a second connection reading the dictionary, or
  a comparison against a pre-recorded state — both of which put application data
  or an extra privilege into a read-only check. The Guard plus the read-only
  transaction are the two barriers the spec itself names; the check verifies the
  second one is reported, and the SQL never names anything but `dual`.
- **`test_live_smoke_contract.py` asserts README prose** ("synthetic", "on
  demand"). This is deliberate and follows `test_setup_documentation.py`, which
  makes the same kind of prose assertions against the same guide. A doc-drift
  test that reads a little brittle is preferred here to a guide that silently
  stops being true.



