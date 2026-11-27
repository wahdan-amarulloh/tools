# oracle-dev

A read-only window from Claude Code into the Oracle 11g Dev Database of the PKP
application. Claude can list Objects, run a capped query and fetch one Object's
DDL. The Guard refuses anything that writes or changes structure, and every
accepted query runs in a read-only transaction — with one residual risk, stated
in section 9, that neither barrier closes while the Dev Account is in use.

This guide takes you from a clean machine to a working server. Every startup
failure message the server can produce appears in section 10, word for word,
with its cause and its fix.

---

## 1. What you need before you start

| You need | Why |
| --- | --- |
| The **19c** Oracle Instant Client | The only client library that reaches 11g |
| A **64-bit** Python 3.10 or newer | The agreed interpreter |
| The **Dev Account** name and password | The existing development login |
| The **connect descriptor** of the Dev Database | Supplied by you, not the server |

### Why the 19c client library, and no other

The server connects in **Thick mode**, which means it loads a real Oracle client
library rather than using the pure-Python driver:

- **Thin mode** — the driver's pure-Python mode — only reaches Oracle **12.1** and
  later. The Dev Database is **11g**, so Thin mode cannot connect at all.
- An **older** client library is also out. This driver can only use Oracle Client
  **Release 19 or later**, so 11g, 12c and 18c libraries are below the minimum
  and the load fails rather than degrading. (Older releases of this driver pair
  with older clients, but then the client is too old to reach this driver's other
  requirements — 19 is where both sides line up.)
- The **21c** client library drops **11g** from its supported database list. It
  would connect and then fail in ways that are hard to diagnose.
- The **19c** client library is the one release that is new enough for the driver
  and old enough for the Dev Database. 19c it is.

If you are unsure what you have, the client library's own version is in
`C:\oracle\instantclient_19_25\oci.dll` — the folder name from Oracle's zip
(`instantclient_19_25`) carries it, and the start of section 10's messages quotes
the folder you configured, so a wrong version is easy to spot there.

Download the **19c Instant Client, Basic package** for Windows x64 from Oracle,
and unzip it somewhere stable, for example `C:\oracle\instantclient_19_25`. Do
not put it under a temporary folder; the server loads it on every start.

---

## 2. Match the interpreter and the library in bitness

A 64-bit Python cannot load a 32-bit client library. Both sides must be 64-bit,
which is what was agreed — and the driver's complaint about it names the library
it could not load, not the mismatch, so it is worth checking both sides before
reading that message.

**Check the interpreter:**

```powershell
python -c "import platform, sys; print(platform.architecture()[0], sys.maxsize > 2**32)"
```

`64bit True` is what you want. If it says `32bit False`, install a 64-bit Python
and use that one.

**Check the client library:**

```powershell
$bytes   = [IO.File]::ReadAllBytes('C:\oracle\instantclient_19_25\oci.dll')
$pe      = [BitConverter]::ToInt32($bytes, 0x3C)
$machine = [BitConverter]::ToUInt16($bytes, $pe + 4)
if ($machine -eq 0x8664) { '64-bit (x64)' } elseif ($machine -eq 0x014C) { '32-bit (x86)' } else { "other: 0x{0:X4}" -f $machine }
```

`64-bit (x64)` is what you want. This reads the PE header's machine field, which
is the only place the architecture is actually recorded — the file's Properties
dialog and its version info say nothing about it. If the two do not match,
replace the client library with the build matching your interpreter. Do not try
to make the 32-bit pair work — some diagnostics behave differently there and the
agreed configuration is 64-bit on both sides.

**Note:** the `oci.dll` folder must be the one containing `oci.dll` itself. Point
`ORACLE_DEV_CLIENT_LIB` at that folder, or straight at `oci.dll`; both are
accepted.

---

## 3. Supply the connect descriptor

The server takes one database, described by a single string. Which spelling you
use depends on how your DBA exposed it.

**Easy Connect with a service name** — the modern spelling:

```
dbhost.example:1521/PKPDEV
```

**Easy Connect with a SID** — for a database listening with a SID:

```
dbhost.example:1521:PKPDEV
```

- The part before `1521` is the host, `1521` is the listener port.
- A `/` means **service name**; a `:` means **SID**. They are not
  interchangeable — the listener answers with ORA-12514 if you name the wrong
  kind.
- Ask the DBA which one the Dev Database is registered as if you are unsure. The
  server does not guess; it passes the descriptor to the driver unchanged.

---

## 4. Set the environment variables

Configuration is **environment variables only**. Nothing secret is read from a
file, so nothing secret can be committed by accident.

| Variable | Holds | Example |
| --- | --- | --- |
| `ORACLE_DEV_USER` | Dev Account name | `pkp` |
| `ORACLE_DEV_PASSWORD` | Dev Account password | `<your-password>` |
| `ORACLE_DEV_DSN` | Connect descriptor | `dbhost.example:1521/PKPDEV` |
| `ORACLE_DEV_CLIENT_LIB` | Folder with `oci.dll` | `C:\oracle\instantclient_19_25` |

Set them for your user, then open a new terminal so the change takes effect:

```powershell
[Environment]::SetEnvironmentVariable('ORACLE_DEV_USER', 'pkp', 'User')
[Environment]::SetEnvironmentVariable('ORACLE_DEV_PASSWORD', '<your-password>', 'User')
[Environment]::SetEnvironmentVariable('ORACLE_DEV_DSN', 'dbhost.example:1521/PKPDEV', 'User')
[Environment]::SetEnvironmentVariable('ORACLE_DEV_CLIENT_LIB', 'C:\oracle\instantclient_19_25', 'User')
```

The examples above are placeholders. Never write a real password into a file in
this repository, into an issue, or into a ticket comment.

---

## 5. Install the server

The server's code lives outside the ticket workspace, in `D:\Tools\oracle-mcp-dev`.

```powershell
cd D:\Tools\oracle-mcp-dev
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

That installs `mcp` and `oracledb` and puts an `oracle-dev` command in the
virtual environment. To run it by hand and see the startup warning:

```powershell
.venv\Scripts\python.exe -m oracle_dev_mcp
```

You should see, on standard error:

```
WARNING: the connected Dev Account is not verified read-only and can write. The Guard is the only barrier until a Read-only Account is provided.
```

The warning appears only after configuration and the connection both succeed,
because the process connects before it starts serving. If the run stops on an
`oracle-dev cannot start:` line instead, the configuration or the connection is
the fault — fix it as section 10 describes, then run the command again.

That process is then waiting for MCP messages on standard input. Stop it with
Ctrl+C; it is started by Claude Code, not by hand, when in real use.

---

## 6. Register the instance for the ticket workspace

Claude Code starts the server from `.mcp.json` at the root of the ticket
workspace (`D:\tools`). The registration references **variable names only**;
Claude Code substitutes the values from your environment when it launches the
server.

```json
{
  "mcpServers": {
    "oracle-dev": {
      "command": "D:\\Tools\\oracle-mcp-dev\\.venv\\Scripts\\python.exe",
      "args": ["-m", "oracle_dev_mcp"],
      "env": {
        "PYTHONPATH": "D:\\Tools\\oracle-mcp-dev\\src",
        "ORACLE_DEV_USER": "${ORACLE_DEV_USER}",
        "ORACLE_DEV_PASSWORD": "${ORACLE_DEV_PASSWORD}",
        "ORACLE_DEV_DSN": "${ORACLE_DEV_DSN}",
        "ORACLE_DEV_CLIENT_LIB": "${ORACLE_DEV_CLIENT_LIB}"
      }
    }
  }
}
```

`.claude/settings.json` allows exactly the three Tools and nothing else, so a
broader database permission is never one approval away:

```json
{
  "enableAllProjectMcpServers": false,
  "enabledMcpjsonServers": ["oracle-dev"],
  "permissions": {
    "allow": [
      "mcp__oracle-dev__list_objects",
      "mcp__oracle-dev__run_query",
      "mcp__oracle-dev__get_ddl"
    ]
  }
}
```

The three Tools are `list_objects`, `run_query` and `get_ddl`. There is no
describe-table Tool, no execution-plan Tool and no way to run PL/SQL: column
metadata comes from querying the data dictionary through `run_query`.

---

## 7. Add a second environment later

Another environment is **another registered instance**, with **no code change**.
Add a second entry to `.mcp.json` with its own name and its own variables, then
allow its Tools in `.claude/settings.json`:

```json
{
  "mcpServers": {
    "oracle-dev": { "...": "as above" },
    "oracle-test": {
      "command": "D:\\Tools\\oracle-mcp-dev\\.venv\\Scripts\\python.exe",
      "args": ["-m", "oracle_dev_mcp"],
      "env": {
        "PYTHONPATH": "D:\\Tools\\oracle-mcp-dev\\src",
        "ORACLE_DEV_USER": "${ORACLE_TEST_USER}",
        "ORACLE_DEV_PASSWORD": "${ORACLE_TEST_PASSWORD}",
        "ORACLE_DEV_DSN": "${ORACLE_TEST_DSN}",
        "ORACLE_DEV_CLIENT_LIB": "${ORACLE_TEST_CLIENT_LIB}"
      }
    }
  }
}
```

One server instance is one database, always. Two databases means two instances,
which is what keeps it obvious which database Claude is looking at. The variables
may hold any names you like; the server only ever reads the four it documents,
so map the second environment's values onto those four names in that entry.

---

## 8. What the server does, while you use it

- **Audit Log.** Every Tool call — accepted or refused — appends one JSON line to
  `%LOCALAPPDATA%\oracle-mcp-dev\audit.jsonl`. That is outside every repository,
  so it can never be committed. It records the time, the Tool, the SQL or
  parameters, the row count, the duration and the outcome, plus the Guard's
  refusal reason when there was one. It never records the data returned, so the
  log is not a copy of the Dev Database.
- **Guard.** A submitted query must be exactly one `SELECT` or `WITH` statement.
  Writes and structure changes are refused by keyword, `FOR UPDATE` is refused,
  and references to the built-in `DBMS_` and `UTL_` packages are refused. A
  refusal happens before the database is contacted, so a refusal carries no risk
  and costs nothing. Every accepted query then asks for a read-only transaction
  and is always rolled back. Asking can fail — a stand-in account may not be
  allowed to — and when it does, the result says so: `read_only_transaction` is
  `false`, meaning the Guard was the only barrier for that call.
- **Limits.** A query returns 100 rows and 30 seconds by default. Asking for more
  is clamped to 1,000 rows and 60 seconds. A result cut short says so and says
  which limit cut it.

---

## 9. The one risk the Guard cannot close

Read this part before you rely on the Guard.

While the **Dev Account** is in use, a **user-defined function** owned by the
schema that writes through an **autonomous transaction** can still write when it
is called from a `SELECT`. An autonomous transaction commits on its own, outside
the caller's transaction, so the read-only transaction does not stop it, and the
Guard cannot reliably detect it: from the SQL alone, a function call looks like
any other read.

The server says so at every startup, in the warning quoted above: the connected
account is not verified read-only.

The mitigation is the planned move to a **Read-only Account**, which the DBA
provides. When that login exists, pointing the four environment variables at it
is a **configuration change only** — no code changes, and the Guard stays in
place as a second barrier rather than being replaced. Until then, run this server
only against the Dev Database, with a Dev Account that is used for development
work.

---

## 10. Startup failure messages

The server prints on standard error a single line, always shaped:

```
oracle-dev cannot start: <the cause and the fix>
```

Everything below quotes only the part after `oracle-dev cannot start: `, so put
that prefix back when you search for the line you saw. The process also exits
with a code:

| Exit code | Meaning |
| --- | --- |
| `2` | A configuration variable is missing or blank |
| `3` | The client library or the database connection failed |

Each section below quotes one message exactly, with a cause and a fix. The
example values are the ones used above, so the messages match what you would see.

### Missing configuration

```
Missing environment variable(s): ORACLE_DEV_USER, ORACLE_DEV_PASSWORD, ORACLE_DEV_DSN, ORACLE_DEV_CLIENT_LIB. Set the Dev Account name, password, connect descriptor and the location of the 19c client library, then start the server again.
```

**Cause:** one or more of the four variables is unset or blank in the environment
Claude Code handed to the server. Note that the message only lists the variables
that are actually missing, so on your machine it may name fewer.
**Fix:** set them as in section 4, then restart Claude Code — a terminal opened
before the change will still have the old environment.

### Client library not found

```
The Oracle client library (19c) could not be found at C:\oracle\instantclient_19_25. Install the 19c client library and set ORACLE_DEV_CLIENT_LIB to the folder that contains oci.dll, then start the server again.
```

**Cause:** `ORACLE_DEV_CLIENT_LIB` points somewhere without `oci.dll`, or the
Instant Client was never unzipped.
**Fix:** unzip the 19c Basic Instant Client and point the variable at the folder
containing `oci.dll`.

### Wrong bitness

```
The Oracle client library at C:\oracle\instantclient_19_25 is the wrong bitness for this Python interpreter. Install the 19c client library matching the interpreter (both 64-bit, or both 32-bit), then start the server again.
```

**Cause:** a 32-bit library with a 64-bit Python, or the reverse.
**Fix:** follow section 2 until both sides report 64-bit.

### Client library fails to load for another reason

```
The Oracle client library at C:\oracle\instantclient_19_25 could not be loaded: <the driver's own message>
```

**Cause:** the folder is right and the bitness matches, but the load still
failed — a missing Visual C++ runtime, a corrupted unzip, or a dependency the
library needs that is not on the machine.
**Fix:** read the driver's message; it names the missing piece. Re-unzip the
Instant Client from a fresh download, and install the Visual C++ Redistributable
matching the library's bitness.

### Database unreachable (driver-level)

```
The Dev Database is not reachable at the connect descriptor 'dbhost.example:1521/PKPDEV'. Check that the host is up and the listener is running, then start the server again.
```

**Cause:** the driver could not open a connection at all — host down, port closed,
listener stopped, or a DNS name that does not resolve.
**Fix:** check the host and port, check the listener is running, and confirm the
host is resolvable from this machine.

### Nothing listening

```
The Dev Database is not reachable: nothing is listening at the connect descriptor 'dbhost.example:1521/PKPDEV'. Check the host and port, then start the server again.
```

**Cause:** the host answered, but nothing is listening on that port (ORA-12541).
**Fix:** confirm the listener port — 1521 is the default, not a promise — and that
the listener is started.

### Service name not known

```
The Dev Database at 'dbhost.example:1521/PKPDEV' does not know the service name in the connect descriptor. Check whether the descriptor names the right SID or service, then start again.
```

**Cause:** the listener is up but does not serve that name (ORA-12514). This is
the usual result of `/` versus `:` being the wrong way round, or of the wrong
name entirely.
**Fix:** follow section 3. Ask the DBA whether `PKPDEV` is a service name or a
SID, and switch the separator accordingly.

### Connect timed out

```
The Dev Database at 'dbhost.example:1521/PKPDEV' did not answer in time. Check that the host is up and reachable, then start the server again.
```

**Cause:** the connection attempt timed out (ORA-12170) — usually a firewall
dropping packets silently, or a wrong host that resolves but never answers.
**Fix:** check the host, and check whether a firewall between you and the database
allows the port.

### Credentials rejected

```
The Dev Database rejected the Dev Account name or password. Check ORACLE_DEV_USER and ORACLE_DEV_PASSWORD, then start the server again.
```

**Cause:** the database answered with ORA-01017, so the account name or password
is wrong, or the account is locked.
**Fix:** confirm both variables, and ask the DBA whether the account is locked.
The password itself is never echoed into any message.

### Anything else

```
Could not connect to the Dev Database at '<your descriptor>': <the driver's own message>
```

**Cause:** a failure none of the above predicts. The driver's message is passed
through unchanged because it is usually the most precise thing available.
**Fix:** read the driver's message; it names the layer that failed.

---

## 11. Checking it works

Start Claude Code in `D:\tools` and ask it to list packages:

- `list_objects` with `object_type: "package"` returns Packages with their
  validity status and last definition change.
- `run_query` with `SELECT 1 AS one FROM dual` returns one column and one row.
- `get_ddl` for a table you know returns its definition with constraints,
  indexes and comments.

If those three answer, the server is set up. The full end-to-end check against
the real Dev Database is the live smoke check in section 12.

---

## 12. The live smoke checks

The other tests in `tests/` drive a recording stand-in for the database, so they
need neither the client library nor a network. That stand-in proves the Tools
build the right answers; it cannot prove that a **19c** client library in
**Thick mode** reaches your **11g** Dev Database, that the SQL the Guard accepts
really runs there, or that the row and time limits really stop a real query.

The live smoke checks in `tests/live/` prove those, against the real database.
They are **read-only**, they run **on demand**, and they are kept out of the
default run.

### What they prove

- The **Thick-mode** connection succeeds through the **19c** client library, and
  the account connected is the one the variables name.
- `list_objects` returns Objects that really exist in a schema.
- `run_query` returns rows in the documented shape.
- The **row limit** really stops a real query, demonstrated with **synthetic
  rows** built from `dual` by `CONNECT BY LEVEL` — no application data needed.
- The **time limit** really stops a real query, demonstrated by a deliberately
  slow statement built only from the single-row **dummy table** `dual`.
- `get_ddl` returns the expected pieces of a known table, and the specification
  and body of a known package.

They read no application data and write nothing: every statement they submit
reads `dual` or generates its own rows, an accepted query runs in a read-only
transaction, and the Tool rolls it back.

### What you need to run them

The same four variables from section 4 — including the **connect descriptor** of
the Dev Database. Without them the checks are **skipped**, not failed, and each
skip says which variable is missing, so a machine with no reachable database is
never a broken build.

By default the DDL checks discover a table and a package with `list_objects`,
preferring a **VALID** Object (an `INVALID` package has no body, and `get_ddl`
refuses to return half a package). Name them yourself to be sure they are the
Objects you meant:

| Variable | Holds | Example |
| --- | --- | --- |
| `ORACLE_DEV_SMOKE_OWNER` | schema the DDL checks look in | `PKP` |
| `ORACLE_DEV_SMOKE_TABLE` | a known table in that schema | `TICKETS` |
| `ORACLE_DEV_SMOKE_PACKAGE` | a known package in that schema | `PKG_TICKETS` |

### Running them

```powershell
cd D:\Tools\oracle-mcp-dev
.venv\Scripts\python.exe -m pytest tests/live -m live -v
```

The default run — plain `pytest` — excludes them, so the stand-in suite stays
usable with no database. That is why the two are distinguishable: `-m live` is
the only way the real database is touched.

The time-limit check deliberately asks for a statement that runs far longer than
its one-second limit, so it is expected to take a second or two and to end
truncated rather than complete.

