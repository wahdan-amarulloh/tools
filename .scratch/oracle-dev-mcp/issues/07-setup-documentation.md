# 07: Setup documentation

**What to build:** A developer who has never seen this server can get it running from the documentation alone. The guide covers installing the 19c client library, matching 32/64-bit between the Python interpreter and that library, supplying the connect descriptor (SID or service name), setting the remaining environment variables, registering the instance for the ticket workspace, and what each startup failure message means and how to fix it. It also states plainly the residual risk that the Guard cannot detect — a user-defined function that writes through an autonomous transaction — so the reader knows exactly what is and isn't covered while the Dev Account is in use.

**Blocked by:** 06 (get DDL)

## The decisions this must honour

- The **19c client library** is required and the guide says why: Thin mode only reaches Oracle 12.1 and later, and the 21c client library likewise drops 11g.
- Python interpreter and client library must match in **bitness** (both 64-bit as agreed); the guide shows how to check.
- Configuration is **environment variables only**: account, password, connect descriptor (SID or service name, supplied by the developer), and client library location. Registration references environment variable names, never values.
- Agreed identifiers to use in examples: server name `oracle-dev`, Audit Log at `%LOCALAPPDATA%\oracle-mcp-dev\audit.jsonl`, code in `D:\Tools\oracle-mcp-dev`.
- The **residual risk** to state plainly: while the Dev Account is in use, a user-defined function owned by the schema that writes through an autonomous transaction can still write when called from a SELECT. A read-only transaction does not stop this and the Guard cannot reliably detect it. The mitigation is the startup warning plus the planned Read-only Account, which is a configuration change only.

**Status:** resolved

- [x] The guide covers installing the 19c client library and why an older or newer one will not do
- [x] The guide covers matching interpreter and library bitness, including how to check
- [x] The guide explains supplying the connect descriptor for both SID and service name
- [x] The guide lists every environment variable with an example value and no real secret
- [x] The guide covers registering a second instance for another environment, with no code change
- [x] Each startup failure message is listed with the cause and the fix
- [x] The residual risk of side-effecting user-defined functions is stated plainly, with the move to a Read-only Account described as a configuration change only
- [x] Following the guide from scratch reaches a working server

## Comments

Delivered as `oracle-mcp-dev/README.md`, checked by
`oracle-mcp-dev/tests/test_setup_documentation.py` (16 tests).

The test seam is the guide itself: each startup failure is produced through the
real `Settings.from_environment` / `connect` entry points and the resulting
message must appear in the guide verbatim. Reword a message in the code and the
guide test fails until the guide follows.

Notes from implementation and review:

- **The failure table is generated from behaviour, not copied by hand.** Nine
  messages are quoted exactly; the tenth (the generic client-load branch) appends
  the driver's own words, so only its fixed prefix is pinned and the tail appears
  as `<the driver's own message>`.
- **The messages are quoted without the `oracle-dev cannot start: ` prefix,**
  because `__main__` adds it. The guide states the prefix and the two exit codes
  (2 for configuration, 3 for client or connection) separately, so a reader
  searching for the line they saw knows what to look for.
- **The bitness check reads the PE machine field** (`0x8664` for x64, `0x014C`
  for x86). The obvious alternatives do not work: `$_.VersionInfo.FileName`
  prints the file's own path and is identical for both architectures, and the
  Properties dialog is unreliable. Verified against `kernel32.dll`.
- **"Older client" needed care.** This driver (oracledb 26.2) can only load Oracle
  Client Release 19 or later, so 11g/12c/18c libraries fail at load; the guide
  says that, and says 21c drops 11g from the database side.
- **The read-only transaction is stated conditionally.** `_start_read_only` can
  fail and the result reports `read_only_transaction: false`; the guide says so
  rather than implying the barrier always exists.
- **The startup warning only prints after a successful connect,** because
  `main()` connects before `build_server`. The guide tells the reader that, so a
  missing warning is not read as success.
- Sections on the Audit Log, Guard and limits are brief context so the residual
  risk in section 9 is intelligible; not asked for by the ticket, but the risk
  paragraph is meaningless without them.
