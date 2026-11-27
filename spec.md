## Problem Statement

While developing tickets for the PKP application, I constantly need to look at the real shape of the Dev Database: which Objects exist, what a table or package looks like today, and what a few rows of data contain. Today I do this by hand in a SQL client and paste the results into Claude Code, which is slow and loses context. I want Claude Code to look at the Dev Database itself.

The risk is that the only login available right now, the Dev Account, can insert, update, delete and change structure. Giving an AI agent a general-purpose database connection with that login is unacceptable. I need Claude to have a window onto the Dev Database that can read and nothing else, that can never run away with a huge or slow query, and that leaves a trail of everything it did. The database is Oracle 11g, which rules out the simplest connection options of modern drivers.

## Solution

A small MCP server, registered for the ticket workspace in Claude Code, that offers exactly three Tools and nothing more:

1. list the Objects in the Dev Database,
2. run a query with a hard cap on rows and on time,
3. get the DDL of one Object (for a table, together with its Dependents).

Every query passes through a Guard that refuses anything that is not a single plain read. Every Tool call, accepted or refused, is written to an Audit Log. Results come back in a compact, predictable shape, and Oracle errors are passed through unchanged so Claude can correct its own queries. When the DBA later provides a Read-only Account, switching to it is a configuration change only; the Guard stays as a second barrier.

## User Stories

1. As a developer, I want Claude Code to list the Objects in the Dev Database, so that I don't have to open a SQL client to find out what exists.
2. As a developer, I want to filter the Object list by owner, so that I only see objects from the schema I'm working in.
3. As a developer, I want to filter the Object list by Object type (table, view, package, package body, procedure, function, trigger, sequence, index, synonym, type), so that I can find, for example, only packages.
4. As a developer, I want to filter the Object list by a name pattern, so that I can find a family of Objects from a ticket quickly.
5. As a developer, I want each listed Object to show its validity status, so that I can spot invalid packages and triggers at a glance.
6. As a developer, I want each listed Object to show when its definition last changed, so that I can compare it with the DDL I keep from production.
7. As a developer, I want the Object list to be capped and flagged when truncated, so that a broad listing never floods the conversation.
8. As a developer, I want the list to include only Objects the connected account can see, so that the tool needs no administrator privileges.
9. As a developer, I want Claude to run a SELECT against the Dev Database, so that it can check real data while reasoning about a ticket.
10. As a developer, I want queries that start with WITH to be accepted as well as SELECT, so that common table expressions work.
11. As a developer, I want every query limited to a default of 100 rows, so that routine questions return small, readable answers.
12. As a developer, I want every query limited to a default of 30 seconds, so that a mistake never ties up the Dev Database.
13. As a developer, I want Claude to be able to ask for more rows or more time, so that legitimate larger checks are possible.
14. As a developer, I want requests above the ceiling (1,000 rows, 60 seconds) to be clamped rather than honoured, so that the limits cannot be argued away.
15. As a developer, I want a result cut by the row limit to say so, so that Claude doesn't mistake a partial result for the whole table.
16. As a developer, I want a query stopped by the time limit to return what was fetched so far with the reason stated, so that I can see how far it got.
17. As a developer, I want large text and binary columns shortened, so that one wide row cannot consume the conversation.
18. As a developer, I want dates returned in a standard textual form, so that they're unambiguous.
19. As a developer, I want results returned as a compact list of column names plus rows, so that answers cost few tokens.
20. As a developer, I want Oracle errors (error code and message) returned exactly as the database reported them, so that Claude can fix its own SQL.
21. As a developer, I want connection details and credentials never to appear in any result or error, so that nothing secret can leak into a conversation.
22. As a developer, I want Claude to get the DDL of one Object, so that I can see its current definition in the Dev Database.
23. As a developer, I want a table's DDL to include its constraints, so that the picture is complete.
24. As a developer, I want a table's DDL to include its indexes and comments by default, so that I get the whole table definition in one call.
25. As a developer, I want grants to be included only when I ask for them, so that normal output stays clean.
26. As a developer, I want a package or type to return both its specification and its body, so that I never see half of it.
27. As a developer, I want DDL output free of storage and segment clauses and ending with a statement terminator, so that it diffs cleanly against the DDL pulled from production.
28. As a developer, I want the DDL returned as text only, so that the tool never writes into my workspace and I decide where it is saved.
29. As a developer, I want the owner to default to the connected account, so that the common case needs no extra input.
30. As a security-minded developer, I want any statement other than a single SELECT or WITH to be refused before it reaches the database, so that Claude cannot modify anything.
31. As a security-minded developer, I want multiple statements in one submission refused, so that a harmless first statement cannot smuggle a second.
32. As a security-minded developer, I want SELECT ... FOR UPDATE refused, so that Claude cannot lock rows in the Dev Database.
33. As a security-minded developer, I want write and structure-changing keywords refused wherever they appear outside text literals, so that disguised statements are caught.
34. As a security-minded developer, I want calls to the database's built-in DBMS and UTL packages refused in submitted queries, so that side-effecting built-ins cannot be reached through a SELECT.
35. As a security-minded developer, I want every query to run inside a read-only transaction that is always rolled back, so that there is a second barrier behind the Guard.
36. As a security-minded developer, I want a refused query to say clearly why it was refused, so that Claude can rewrite it instead of retrying blindly.
37. As a security-minded developer, I want a refused query to never touch the database at all, so that refusal itself carries no risk.
38. As a security-minded developer, I want a startup warning that the connected account is not verified read-only, so that I'm reminded of the remaining risk while the Dev Account is in use.
39. As a developer, I want that remaining risk (user-defined functions that write on their own) stated plainly, so that I know exactly what is and isn't covered.
40. As a reviewer, I want every Tool call recorded with time, Tool, SQL or parameters, row count, duration and outcome, so that I can reconstruct what Claude did.
41. As a reviewer, I want refused calls recorded together with the refusal reason, so that attempted misuse is visible.
42. As a reviewer, I want the Audit Log to never contain the data returned, so that the log itself is not a copy of the database.
43. As a reviewer, I want the Audit Log kept outside the repository, so that it is never committed.
44. As a developer, I want credentials supplied through environment variables only, so that nothing secret is stored in files that could be committed.
45. As a developer, I want the connection target to be a single database per server instance, so that it is always obvious which database Claude is looking at.
46. As a developer, I want to add another environment later by registering another instance with different settings, so that no code change is needed.
47. As a developer, I want the server registered at project scope for the ticket workspace, so that it is only active where it is meant to be.
48. As a developer, I want the server's code to live outside the ticket workspace, so that it is never mistaken for a ticket folder.
49. As a developer, I want Claude Code's permission settings to allow only these three Tools, so that no other database access can be approved by accident.
50. As a DBA, I want the server to work unchanged when I later provide a Read-only Account, so that tightening security is a configuration change.
51. As a developer on an Oracle 11g database, I want the connection to work despite the old version, so that the tool is usable at all.
52. As a developer, I want clear setup instructions for the database client library, including the 32/64-bit match, so that first-time setup doesn't stall on environment problems.
53. As a developer, I want a startup failure to say plainly what is wrong (client library not found, wrong bitness, unreachable database), so that I can fix it without guessing.

## Implementation Decisions

- **One MCP server**, named for the Dev Database, communicating with Claude Code over standard input/output. Python, using the official MCP SDK and the Oracle driver in **Thick mode**. Thin mode is not an option: it only reaches Oracle 12.1 and later, and the 21c client library likewise drops 11g, so the 19c client library is required.
- **Exactly three Tools**: list Objects, run query, get DDL. No Tool to describe a table: column metadata is obtained by querying the data dictionary through the query Tool.
- **Configuration** is entirely by environment variables: account, password, connect descriptor (SID or service name, to be supplied by the developer), and the client library location. One database per server instance; another environment means another registered instance.
- **list Objects**: reads the set of Objects visible to the connected account (no administrator privilege required). Inputs: owner, Object type, name pattern, limit. Output per row: owner, name, type, validity status, last definition change. Capped and flagged when truncated.
- **run query**:
  - Inputs: the query text plus an optional row limit and an optional time limit. Defaults 100 rows and 30 seconds; requested values are clamped to 1,000 rows and 60 seconds.
  - Oracle 11g has no row-limiting clause, so the row limit is applied on the client side while fetching, with the database also told to stop producing rows. The time limit uses the driver's per-call timeout.
  - Whichever limit is reached first ends the query; the result carries a truncated flag and which limit was hit.
  - Large text/binary values are shortened (default 4,000 characters).
  - Output shape: ordered column names; rows as arrays of values; row count; truncated flag; truncation reason (row limit, time limit, or none); elapsed milliseconds. Dates as ISO text.
  - Errors: the Oracle error code and message verbatim; never connection strings or credentials.
- **get DDL**:
  - Inputs: Object type, Object name, owner (defaults to the connected account), include-Dependents flag, include-grants flag.
  - Uses the database's metadata facility with: pretty printing on, statement terminator on, storage clauses off, segment attributes off, constraints inline.
  - Tables return the table, plus Dependents (indexes and comments) by default; grants only when flagged. Packages and types return specification and body together. All other types return their own DDL.
  - Returns text only; the Tool never writes files.
- **Guard** (applies to submitted queries; evaluated before any database contact):
  1. Exactly one statement; after removing comments it must begin with SELECT or WITH; no statement separator in the middle. Optimizer hints are allowed.
  2. FOR UPDATE refused.
  3. Write and structure-changing keywords refused outside text literals: INSERT, UPDATE, DELETE, MERGE, DROP, ALTER, CREATE, TRUNCATE, GRANT, COMMIT, CALL, BEGIN, DECLARE, EXECUTE.
  4. References to the built-in DBMS_ and UTL_ packages refused in submitted queries (the DDL Tool uses the metadata facility internally and is not affected).
  5. Every accepted query runs in a read-only transaction and is always rolled back.
  A refusal returns the reason and never reaches the database.
- **Accepted residual risk** (explicit decision): while the Dev Account is in use, a user-defined function owned by the schema that writes through an autonomous transaction can still write when called from a SELECT. A read-only transaction does not stop this, and the Guard cannot reliably detect it. Mitigation: a startup warning that the account is not verified read-only, and the planned move to a Read-only Account, which is a configuration change only.
- **Audit Log**: append-only, one JSON record per line, kept in the user's local application data (outside any repository). Each record: time, Tool, SQL or parameters, row count, duration, outcome, and the Guard's refusal reason if refused. Result data is never recorded. Refused calls are recorded too.
- **Registration**: project scope for the ticket workspace; the registration file only references environment variable names. Code lives outside the ticket workspace. Claude Code permission settings allow only the three Tools of this server.
- **Setup documentation**: covers installing the 19c client library, matching 32/64-bit between interpreter and client, supplying the connect descriptor, and plain-language startup failure messages.

## Testing Decisions

- **Single seam: the Tool call.** A test calls one of the three Tools exactly as an MCP client would (name and arguments in; result and Audit Log record out). The database connection is the only injectable dependency. No lower seams are proposed, and no existing seams exist because this is a new standalone component.
- **What makes a good test here:** it asserts only external behaviour: what the caller receives, what is written to the Audit Log, and whether the database was contacted. It never asserts how the Guard parses SQL or how results are assembled internally.
- **Behaviour covered through that seam, against a recording stand-in for the database:**
  - Guard: every refusal rule, including multiple statements, FOR UPDATE, each blocked keyword (also inside comments and text literals, where it must not cause a false refusal), DBMS_/UTL_ references, and hints being allowed. In every refusal case, the stand-in records zero contact with the database.
  - Limits: defaults, clamping above the ceiling, truncated flag and reason for row limit and time limit.
  - Result shape: column/row layout, date formatting, shortening of large values, verbatim error pass-through with no credential or connection detail.
  - Audit Log: one record per call including refusals, correct fields, no result data.
  - Tool inputs and outputs for listing and DDL (including Dependents default, grants only on request, package/type spec plus body, text only).
- **Live smoke tests against the Dev Database** (read-only, run on demand): list Objects returns known Objects; a query returns rows; the row limit and time limit really stop real queries, using synthetic rows and a deliberately slow query built from the single-row dummy table so no application data is needed; get DDL returns the expected pieces for a known table and a known package; the Thick-mode connection works with the 19c client library.
- **Prior art:** none in the current workspace for this kind of component; these tests establish the pattern. The first test written should be one Guard refusal through the Tool call seam.

## Out of Scope

- Any capability to write or change anything in the database, now or later.
- Tools beyond the three (no describe-table Tool, no execution plans, no running PL/SQL).
- Databases other than the Dev Database; other environments are additional instances configured later, not built here.
- Provisioning the Read-only Account (a DBA task).
- Closing the residual risk of side-effecting user-defined functions before a Read-only Account exists.
- Masking or filtering sensitive data (the Dev Database is assumed to contain acceptable data).
- Writing DDL or results to files.
- Thin-mode connections and features specific to Oracle 12c or later.

## Further Notes

- Domain vocabulary is defined in the project's glossary (Dev Database, Dev Account, Read-only Account, Tool, Object, Dependents, Guard, Audit Log); this spec uses those terms.
- No ADR was recorded: none of the decisions was both hard to reverse and a genuine trade-off. The Guard and account choice can be changed through configuration.
- Agreed locations at the time of writing: server code in a dedicated tools folder outside the ticket workspace (`D:\Tools\oracle-mcp-dev`); server name `oracle-dev`; Audit Log under the user's local application data (`%LOCALAPPDATA%\oracle-mcp-dev\audit.jsonl`).
- Inputs needed from the developer at build time: the connect descriptor of the Dev Database (SID or service name), the location of the 19c client library, and confirmation that the Python interpreter and the client library are both 64-bit.
- Triage label to apply when published: `ready-for-agent`.
