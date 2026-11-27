"""The SQL the live smoke checks submit, and why each statement is safe.

Kept apart from the checks themselves so that the SQL can be read, reviewed and
tested without a database. Every statement here reads only the single-row dummy
table ``dual`` or builds its own rows from ``CONNECT BY LEVEL``, so no
application data is touched and nothing is written.

The parser at the bottom exists so a test can prove that last claim instead of
trusting this docstring.
"""

from __future__ import annotations

import re

#: How many rows the row-limit check asks its generator for. Deliberately more
#: than the limit under test, or the check would pass while proving nothing.
ROW_LIMIT_GENERATED = 500

#: The row limit the check submits, and expects to be honoured.
ROW_LIMIT_UNDER_TEST = 10

#: A generated row set: one number per row, no application data involved.
ROW_LIMIT_SQL = f"SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= {ROW_LIMIT_GENERATED}"

#: A deliberately slow statement built from the single-row dummy table alone.
#:
#: Each ``CONNECT BY LEVEL`` turns the one row of ``dual`` into a sequence, and
#: the product of two sequences is what the count has to walk: 10,000 rows each
#: side is a hundred million, which no machine counts inside the smallest time
#: limit the Tool allows. The sequences are inline views rather than a
#: hierarchical query with a join, because 11g does not allow ``CONNECT BY`` after
#: a join — that would be a syntax error, not a slow query.
SLOW_SQL = (
    "SELECT COUNT(*) AS degree FROM "
    "(SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 10000) a, "
    "(SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 10000) b"
)

#: The "a real query returns rows" line, and the shape the documented answer is
#: checked against: one column, one row, one value.
ONE_ROW_SQL = "SELECT COUNT(*) AS one FROM dual"

#: Who is connected and to what, read from the session itself. Used to check the
#: account is the one the variables name, and to find the schema the DDL checks
#: look in when the developer has not named one.
SESSION_QUERIES = (
    "SELECT SYS_CONTEXT('USERENV', 'DB_NAME') AS db_name, "
    "SYS_CONTEXT('USERENV', 'SERVER_HOST') AS server_host, "
    "SYS_CONTEXT('USERENV', 'SESSION_USER') AS session_user FROM dual",
)

#: Every statement a check may submit. The contract test guards each one.
ALL_SQL = (ONE_ROW_SQL, ROW_LIMIT_SQL, SLOW_SQL, *SESSION_QUERIES)

#: Environment variable names the checks document and read, beyond the four the
#: server already requires. Each pins one Object for the DDL checks, so a
#: developer who knows their database can name it instead of discovering it.
OVERRIDE_VARIABLES = (
    "ORACLE_DEV_SMOKE_OWNER",
    "ORACLE_DEV_SMOKE_TABLE",
    "ORACLE_DEV_SMOKE_PACKAGE",
)

#: The dummy table every statement is allowed to read.
DUMMY_TABLE = "dual"

_TABLE_NAME = r"(?:[A-Za-z0-9_$#]+\.)?[A-Za-z0-9_$#]+"

#: A ``FROM`` clause runs until one of these words, so a comma-separated list of
#: tables is seen whole rather than only its first name.
_CLAUSE_END = re.compile(
    r"\b(?:WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|CONNECT\s+BY|START\s+WITH|UNION|MINUS|"
    r"INTERSECT|MODEL|PIVOT|UNPIVOT|OFFSET|FETCH)\b",
    re.IGNORECASE,
)

_FROM_CLAUSE = re.compile(r"\bFROM\b(.*?)(?=\bWHERE\b|\bGROUP\b|\bORDER\b|\bHAVING\b|"
                          r"\bCONNECT\b|\bSTART\b|\bUNION\b|\bMINUS\b|\bINTERSECT\b|$)",
                          re.IGNORECASE | re.DOTALL)

_JOIN = re.compile(r"\bJOIN\s+(" + _TABLE_NAME + r")", re.IGNORECASE)

_INLINE_VIEW = re.compile(r"\(\s*(SELECT|WITH)\b", re.IGNORECASE)


def table_references(sql: str) -> set[str]:
    """Every table name a statement reads, lower-cased, aliases and views dropped.

    Handles the spellings Oracle reads as a table source: a ``FROM`` list,
    comma-separated or not, and each ``JOIN``. An inline view is a query, not a
    table, so its own ``FROM`` is found by the same walk rather than counted as a
    table named ``SELECT``.
    """
    found: set[str] = set()

    for clause in _FROM_CLAUSE.finditer(sql):
        body = _CLAUSE_END.sub(" ", clause.group(1))
        for item in _split_sources(body):
            if _INLINE_VIEW.match(item):
                # An inline view is a query, not a table: its own sources are
                # read by recursing into it, because the outer walk only sees
                # its opening parenthesis.
                inner = _inline_view_body(item)
                if inner:
                    found |= table_references(inner)
                continue
            name = _leading_name(item)
            if name:
                found.add(name.lower())

    for match in _JOIN.finditer(sql):
        found.add(match.group(1).lower())

    return found


def _inline_view_body(item: str) -> str | None:
    """The query inside an inline view item, or None when it is not one."""
    start = item.find("(")
    if start == -1:
        return None
    depth = 0
    for index in range(start, len(item)):
        if item[index] == "(":
            depth += 1
        elif item[index] == ")":
            depth -= 1
            if depth == 0:
                return item[start + 1 : index]
    return None


def _split_sources(body: str) -> list[str]:
    """The items of a FROM list, split on commas that are not inside a subquery."""
    items: list[str] = []
    depth = 0
    current: list[str] = []
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            items.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    items.append("".join(current).strip())
    return [item for item in items if item]


def _leading_name(item: str) -> str | None:
    """The table name an item begins with, or None when it begins with a query."""
    match = re.match(r"\s*(" + _TABLE_NAME + r")", item)
    return None if match is None else match.group(1)


def application_tables_used(statements: tuple[str, ...] = ALL_SQL) -> set[str]:
    """Table names among these statements that are not the dummy table."""
    tables: set[str] = set()
    for sql in statements:
        tables |= table_references(sql)
    return tables - {DUMMY_TABLE}
