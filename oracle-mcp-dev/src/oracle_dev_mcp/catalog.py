"""list Objects: what the connected account can see in the Dev Database.

Reads ALL_OBJECTS, so the set is exactly what the account is allowed to see and
no administrator privilege is involved.
"""

from __future__ import annotations

from datetime import date, datetime

from .models import ListObjectsResult, ObjectRow

#: Object types this Tool reports. `PACKAGE BODY` matters because a package and
#: its body are two separate Objects in the dictionary.
OBJECT_TYPES = (
    "TABLE",
    "VIEW",
    "PACKAGE",
    "PACKAGE BODY",
    "PROCEDURE",
    "FUNCTION",
    "TRIGGER",
    "SEQUENCE",
    "INDEX",
    "SYNONYM",
    "TYPE",
)

DEFAULT_LIMIT = 200
MAX_LIMIT = 1000

_BASE_SQL = """
SELECT owner,
       object_name,
       object_type,
       status,
       last_ddl_time
  FROM all_objects
 WHERE object_type IN ({types})
   AND ROWNUM <= :row_cap
""".strip().format(types=", ".join(f"'{name}'" for name in OBJECT_TYPES))


def list_objects(
    connection,
    *,
    owner: str | None = None,
    object_type: str | None = None,
    name_pattern: str | None = None,
    limit: int | None = None,
) -> ListObjectsResult:
    """Return the Objects the connected account can see, capped and flagged."""
    cap = DEFAULT_LIMIT if limit is None else max(1, min(int(limit), MAX_LIMIT))

    clauses = []
    params: dict[str, object] = {"row_cap": cap + 1}
    if owner:
        clauses.append("owner = :owner")
        params["owner"] = owner.upper()
    if object_type:
        wanted = object_type.upper()
        if wanted not in OBJECT_TYPES:
            return ListObjectsResult(objects=[], truncated=False)
        clauses.append("object_type = :object_type")
        params["object_type"] = wanted
    if name_pattern:
        clauses.append("object_name LIKE :name_pattern")
        params["name_pattern"] = name_pattern.upper()

    sql = _BASE_SQL
    if clauses:
        sql += "\n   AND " + "\n   AND ".join(clauses)
    sql += "\n ORDER BY owner, object_name"

    rows: list[ObjectRow] = []
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        while len(rows) <= cap:
            batch = cursor.fetchmany(cap + 1 - len(rows))
            if not batch:
                break
            for record in batch:
                rows.append(
                    ObjectRow(
                        owner=record[0],
                        name=record[1],
                        type=record[2],
                        status=record[3],
                        last_ddl_time=_iso(record[4]),
                    )
                )

    truncated = len(rows) > cap
    return ListObjectsResult(objects=rows[:cap], truncated=truncated)


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)
