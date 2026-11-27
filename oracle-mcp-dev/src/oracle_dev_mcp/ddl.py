"""get DDL: one Object's current definition, as text.

The database's own metadata facility writes it, with the transforms that make it
diffable: pretty printed, no storage or segment clauses, constraints inline. The
Tool only chooses what to ask for and joins the answers.

A package is two Objects in the dictionary and a type may be two as well, so
those are fetched as a pair — half a package is worse than none, because it reads
as the whole thing. A table's Dependents (its indexes and comments) come with it
by default; grants are a separate ask, because they are noise in a diff.

Text is the whole output. Nothing here writes a file; where the definition is
saved is the developer's decision.
"""

from __future__ import annotations

from .connection import error_code_of
from .models import DdlResult

#: The transform that produced a definition ends a statement of its own. SQL ends
#: on ``;``; a PL/SQL unit ends on ``/``. Getting this wrong is what makes a
#: definition look right and refuse to run, so the terminator is chosen from what
#: the definition actually holds rather than assumed.
SQL_TERMINATOR = ";"
PLSQL_TERMINATOR = "/"

#: A definition of one of these is PL/SQL and ends on ``/``. A plain object type
#: (``CREATE TYPE ... AS OBJECT (...)``) is SQL and ends on ``;``; it is the type's
#: *body* that is PL/SQL. Choosing from the last part's type rather than the whole
#: answer is what makes a spec-plus-body pair end correctly.
#:
#: Every type here carries the underscore spelling that ``_normalise_type``
#: produces, because that is the spelling the rest of this module asks by. The
#: dictionary accepts the space too, but one spelling is what stops the two
#: drifting apart.
_PLSQL_UNITS = (
    "PACKAGE",
    "PACKAGE_BODY",
    "TYPE_BODY",
    "PROCEDURE",
    "FUNCTION",
    "TRIGGER",
)

#: Exceptions to the transformations, as ``name``, ``value`` pairs. Pretty
#: printing and the terminator are asked for; storage, segment and tablespace
#: clauses are not, because they differ per environment and would defeat a diff
#: against production. Constraints are inline rather than ALTERs, so the table
#: reads as one statement.
TRANSFORMS = (
    ("PRETTY", "TRUE"),
    ("SQLTERMINATOR", "TRUE"),
    ("SEGMENT_ATTRIBUTES", "FALSE"),
    ("STORAGE", "FALSE"),
    ("TABLESPACE", "FALSE"),
    ("CONSTRAINTS", "TRUE"),
    ("CONSTRAINTS_AS_ALTER", "FALSE"),
)

#: Object types the dictionary splits into a specification and a body, and whether
#: the body is guaranteed to exist. Asking for both is what stops Claude reading a
#: package and believing it has the code; but a plain object type legitimately has
#: no body, so its absence is not the same failure as a package missing its code.
_SPEC_AND_BODY = {
    "PACKAGE": ("PACKAGE_BODY", True),
    "TYPE": ("TYPE_BODY", False),
}

#: What a table's Dependents are, in the order they read best under it.
_DEPENDENT_TYPES = ("INDEX", "COMMENT")

#: The type the dictionary uses for grants on an Object.
_GRANT_TYPE = "OBJECT_GRANT"

_SESSION_TRANSFORM = "BEGIN DBMS_METADATA.SET_TRANSFORM_PARAM(" \
    "DBMS_METADATA.SESSION_TRANSFORM, :p_name, :p_value); END;"

_CONNECTED_SCHEMA_SQL = "SELECT SYS_CONTEXT('USERENV', 'SESSION_USER') FROM dual"

_GET_DDL_SQL = (
    "SELECT DBMS_METADATA.GET_DDL(:object_type, :name, :schema) FROM dual"
)

_GET_DEPENDENT_DDL_SQL = (
    "SELECT DBMS_METADATA.GET_DEPENDENT_DDL(:object_type, :name, :schema) FROM dual"
)


class DdlUnavailable(Exception):
    """The Object is not there for this account, with a message to act on."""

    def __init__(self, message: str):
        super().__init__(message)
        self.reason = message


def get_ddl(
    connection,
    *,
    object_type: str,
    name: str,
    owner: str | None = None,
    include_dependents: bool = True,
    include_grants: bool = False,
) -> DdlResult:
    """Return one Object's definition as text, and nothing else.

    Raises:
        DdlUnavailable: when the Object is unknown or not visible to the account.
    """
    wanted_type = _normalise_type(object_type)
    wanted_name = _normalise_name(name)

    with connection.cursor() as cursor:
        schema = _normalise_name(owner) if owner else _connected_schema(cursor)
        _apply_transforms(cursor)

        parts = [_fetch_ddl(cursor, wanted_type, wanted_name, schema)]
        last_type = wanted_type

        pair = _SPEC_AND_BODY.get(wanted_type)
        if pair is not None:
            body_type, body_required = pair
            body = _fetch_optional(cursor, body_type, wanted_name, schema)
            if body is None and body_required:
                # Half a package reads as the whole thing, which is the one
                # outcome worse than none. A plain type has no body at all.
                raise DdlUnavailable(
                    f"The {wanted_type} '{wanted_name}' in schema '{schema}' has no "
                    f"{body_type.replace('_', ' ').lower()} that this account can see, so "
                    "its code would be half the picture. Check it with list_objects, then "
                    "ask again — a missing body is usually a package that failed to compile."
                )
            if body is not None:
                parts.append(body)
                last_type = body_type

        if include_dependents and wanted_type == "TABLE":
            # Dependents are a table's indexes and comments, and only a table
            # has them; asking the dictionary for a view's indexes is a question
            # whose only honest answer is a refusal.
            dependents = _fetch_dependents(cursor, wanted_name, schema)
            if dependents:
                parts.extend(dependents)
                last_type = _DEPENDENT_TYPES[-1]

        if include_grants:
            grant = _fetch_dependent(cursor, _GRANT_TYPE, wanted_name, schema)
            if grant is not None:
                # An Object with no grants legitimately answers with none.
                parts.append(grant)
                last_type = _GRANT_TYPE

    return DdlResult(ddl=_join(parts, last_type))


def _normalise_type(object_type: str) -> str:
    """The type as the dictionary spells it: upper case, words joined by ``_``.

    A caller who writes "package body" or "package_body" means the same Object,
    so both spellings are accepted rather than one being silently wrong.
    """
    return "_".join(object_type.strip().upper().split())


def _normalise_name(name: str) -> str:
    """The name as the dictionary stores it, honouring a quoted identifier.

    An ordinary Oracle name is stored upper-cased, so "tickets" and "TICKETS" are
    the same Object. A double-quoted name is case-sensitive and is stored exactly
    as written, so upper-casing "MixedCase" would look for an Object that does not
    exist and report it missing. The quotes are dropped because the metadata
    facility takes the bare name.
    """
    stripped = name.strip()
    if len(stripped) >= 2 and stripped.startswith('"') and stripped.endswith('"'):
        return stripped[1:-1]
    return stripped.upper()


def _connected_schema(cursor) -> str:
    """The schema the connected account works in, which is the default owner.

    Read from the session's user rather than CURRENT_SCHEMA, because an
    ``ALTER SESSION SET CURRENT_SCHEMA`` moves the latter to somewhere the account
    did not connect as, and the ticket's default is the connected account.
    """
    cursor.execute(_CONNECTED_SCHEMA_SQL)
    row = cursor.fetchone()
    if not row or not row[0]:
        raise DdlUnavailable(
            "The connected account's own schema could not be read, so the owner "
            "of the Object is unknown. Pass owner explicitly and try again."
        )
    return str(row[0])


def _apply_transforms(cursor) -> None:
    """Set every transform for this session, so each fetch is formatted the same."""
    for transform, value in TRANSFORMS:
        cursor.execute(_SESSION_TRANSFORM, {"p_name": transform, "p_value": value})


def _fetch_ddl(cursor, object_type: str, name: str, schema: str) -> str:
    """One Object's own definition, or a message saying why there is none.

    A NULL column means the definition could not be produced, which is as much a
    missing answer as an empty result: neither is a definition to hand back.
    """
    definition = _fetch_one(cursor, _GET_DDL_SQL, object_type, name, schema)
    if definition is None:
        raise DdlUnavailable(_missing(object_type, name, schema))
    return definition


def _text(value) -> str:
    """The definition as a string.

    The metadata facility returns CLOB, which the driver hands back as a LOB
    object rather than text, so it is read whole here. Reading it is safe: the
    value is the database's own output, not application data.
    """
    if isinstance(value, str):
        return value
    reader = getattr(value, "read", None)
    if callable(reader):
        return reader()
    return str(value)


def _fetch_optional(cursor, object_type: str, name: str, schema: str) -> str | None:
    """A definition that is allowed not to exist, or None when it does not."""
    try:
        return _fetch_ddl(cursor, object_type, name, schema)
    except DdlUnavailable:
        return None


def _fetch_dependents(cursor, name: str, schema: str) -> list[str]:
    """A table's indexes and comments, in a fixed order, skipping what is absent.

    A table with no index and no comment legitimately answers with neither, so a
    missing Dependent is not a failure the way a missing Object is.
    """
    return [
        text
        for text in (
            _fetch_dependent(cursor, dependent, name, schema)
            for dependent in _DEPENDENT_TYPES
        )
        if text
    ]


def _fetch_dependent(cursor, dependent_type: str, name: str, schema: str) -> str | None:
    """One Dependent definition, or None when the Object has none of that kind.

    A table with no index, or an Object with no grants, is a legitimate answer,
    and the dictionary expresses it as an ORA-31603 from this call. That is why
    the refusal is caught here: a missing Dependent is not a missing Object.
    """
    try:
        return _fetch_one(cursor, _GET_DEPENDENT_DDL_SQL, dependent_type, name, schema)
    except DdlUnavailable:
        return None


def _fetch_one(cursor, sql: str, object_type: str, name: str, schema: str) -> str | None:
    """Run one metadata fetch that answers with a single row, and read its text.

    The metadata facility answers one row or raises, so the fetch is a single row
    and no batching is needed. A NULL column means no definition was produced —
    for a Dependent that is absence, and the caller decides which it is.
    """
    try:
        cursor.execute(sql, {"object_type": object_type, "name": name, "schema": schema})
        row = cursor.fetchone()
    except Exception as exc:  # noqa: BLE001 - the database's own refusal, explained
        if error_code_of(exc) == 31603:
            raise DdlUnavailable(_missing(object_type, name, schema)) from exc
        raise
    if not row or row[0] is None:
        return None
    return _text(row[0])


def _missing(object_type: str, name: str, schema: str) -> str:
    """Say what was asked for, where it was looked for, and how to find the real name.

    An Object can be absent or merely invisible to this account; the account is
    not told which, so the message does not guess and points at the listing Tool
    instead, which shows exactly what is visible.
    """
    return (
        f"No {object_type} named '{name}' is in schema '{schema}' that this account "
        f"can see. Check the name and the owner with list_objects, then ask again."
    )


def _join(parts: list[str], last_type: str) -> str:
    """Join the definitions with blank lines and exactly one terminator at the end.

    The metadata facility's own SQLTERMINATOR writes a terminator inside each
    definition — ``;`` for SQL, ``/`` for PL/SQL — so trailing terminators are
    dropped from every part and one is chosen for the whole text from the type of
    the last definition joined. That is why the caller tracks which type came
    last: a package ends on ``/``, a table with a trailing ``GRANT`` on ``;``.
    """
    cleaned = [_strip_terminator(part.strip()) for part in parts if part and part.strip()]
    return "\n\n".join(cleaned) + _terminator_for(last_type)


def _terminator_for(object_type: str) -> str:
    """The one terminator the joined text ends on, chosen from the last part's type."""
    if object_type in _PLSQL_UNITS:
        return PLSQL_TERMINATOR
    return SQL_TERMINATOR


def _strip_terminator(text: str) -> str:
    """Drop a trailing ``;`` or ``/`` so the joined text carries exactly one."""
    if text.endswith(SQL_TERMINATOR) or text.endswith(PLSQL_TERMINATOR):
        return text[:-1].rstrip()
    return text
