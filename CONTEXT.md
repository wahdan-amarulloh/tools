# Oracle Dev MCP

A read-only window from Claude Code into the Oracle 11g development database of the PKP application. It exists so Claude can inspect Objects and sample data while developing tickets, without ever being able to change anything.

## Language

**Dev Database**:
The non-production Oracle 11g database this server is attached to. It is the only database in scope.
_Avoid_: DB, prod, production

**Dev Account**:
The existing development login the server uses for now. It is able to write, so it is not itself a safety boundary.
_Avoid_: dev user, application user

**Read-only Account**:
A login that can only read, to be provided by the DBA later. It replaces the Dev Account and turns the Guard from the sole barrier into a second one.
_Avoid_: readonly user, safe user

**Tool**:
One of exactly three capabilities offered to Claude: list Objects, run a query, get an Object's DDL. Nothing else is offered.
_Avoid_: command, endpoint, function

**Object**:
Any named item in the Dev Database that the connected account can see: a table, view, package, procedure, function, trigger, sequence, index, synonym or type.
_Avoid_: entity, table (when any type is meant)

**Dependents**:
The indexes and comments that belong to a table, returned together with the table's DDL on request.
_Avoid_: related objects, children

**Guard**:
The rule that decides whether a submitted query may run at all. While the Dev Account is in use, it is the only thing standing between Claude and a write.
_Avoid_: filter, validator, sanitizer

**Audit Log**:
The local, append-only record of every Tool call, including calls the Guard refused. It never contains the data returned.
_Avoid_: history, trace
