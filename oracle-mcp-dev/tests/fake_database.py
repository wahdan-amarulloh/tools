"""A recording stand-in for the Dev Database.

It behaves like a small data dictionary: it applies the filters the listing asks
for, so tests assert on what a caller receives rather than on the SQL text. It
also records every contact, so a test can assert whether the database was
touched at all.
"""

from __future__ import annotations

import re
from datetime import datetime


class FakeCursor:
    def __init__(self, connection: "FakeConnection"):
        self._connection = connection
        self._rows: list[tuple] = []
        self._index = 0
        self.description: list[tuple] | None = None
        self.arraysize = 1
        self.prefetchrows = 1

    def execute(self, sql: str, params: dict | None = None):
        self._connection.contacts.append((sql, params))
        self._rows, self.description = self._connection.handle(sql, params or {})
        self._index = 0

    def fetchone(self):
        row = self._rows[self._index] if self._index < len(self._rows) else None
        self._index += 1 if row is not None else 0
        return row

    def fetchmany(self, size: int):
        self._connection.fetches.append(size)
        self._connection.maybe_time_out()
        chunk = self._rows[self._index : self._index + size]
        self._index += len(chunk)
        return chunk

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeDdl:
    """The stand-in's metadata facility: what GET_DDL and GET_DEPENDENT_DDL return.

    Keyed by ``(owner, type, name)``, with the type spelled as the database spells
    it — ``PACKAGE`` and ``PACKAGE_BODY`` are two separate entries, because a
    package and its body are two Objects. Every request and every transform
    parameter is recorded, so a test can see what the Tool asked the database for.
    """

    def __init__(
        self,
        objects: dict[tuple[str, str, str], str] | None = None,
        dependents: dict[tuple[str, str, str], str] | None = None,
        grants: dict[tuple[str, str], str] | None = None,
        current_schema: str = "PKP",
    ):
        self.objects = objects or {}
        self.dependents = dependents or {}
        self.grants = grants or {}
        self.current_schema = current_schema
        self.transform_params: dict[str, str] = {}
        self.requests: list[tuple[str, str, str, str]] = []

    def _lookup(self, table: dict, object_type: str, name: str, schema: str):
        """Find an entry, trying the name exactly as given before upper-casing.

        A quoted identifier is case-sensitive and is stored verbatim, so an exact
        match has to win over the upper-cased one.
        """
        for key in (
            (schema.upper(), object_type.upper(), name),
            (schema.upper(), object_type.upper(), name.upper()),
        ):
            if key in table:
                return table[key]
        return None

    def ddl_for(self, object_type: str, name: str, schema: str) -> str:
        self.requests.append(("GET_DDL", object_type, name, schema))
        text = self._lookup(self.objects, object_type, name, schema)
        if text is None:
            raise FakeOracleError(
                31603,
                f'ORA-31603: object "{name}" of type {object_type.upper()} '
                f'not found in schema "{schema.upper()}"',
            )
        return text

    def dependent_for(self, object_type: str, name: str, schema: str) -> str | None:
        self.requests.append(("GET_DEPENDENT_DDL", object_type, name, schema))
        return self._lookup(self.dependents, object_type, name, schema)

    def grant_for(self, name: str, schema: str) -> str | None:
        self.requests.append(("GET_DEPENDENT_DDL", "OBJECT_GRANT", name, schema))
        for key in ((schema.upper(), name), (schema.upper(), name.upper())):
            if key in self.grants:
                return self.grants[key]
        return None


class FakeConnection:
    """Holds a tiny catalogue of objects and answers dictionary queries.

    Also answers one scripted SELECT, so the query Tool has something real to
    read, and can be told to fail or to stop producing rows part way through.
    """

    def __init__(
        self,
        objects: list[dict] | None = None,
        fail: Exception | None = None,
        *,
        columns: list[str] | None = None,
        rows: list[tuple] | None = None,
        time_out_after: int | None = None,
        error: Exception | None = None,
        ddl: FakeDdl | None = None,
    ):
        self.objects = objects or []
        self.fail = fail
        self.columns = columns or []
        self.query_rows = rows or []
        self.time_out_after = time_out_after
        self.error = error
        self.ddl = ddl if ddl is not None else FakeDdl()
        self.contacts: list[tuple[str, dict]] = []
        self.fetches: list[int] = []
        self.rollbacks = 0
        self.call_timeout: int | None = None
        self.last_cursor: FakeCursor | None = None
        self.fail_preamble = False

    def cursor(self):
        if self.fail is not None:
            raise self.fail
        self.last_cursor = FakeCursor(self)
        return self.last_cursor

    def close(self):
        pass

    def rollback(self):
        self.rollbacks += 1

    def maybe_time_out(self):
        """Raise the driver's timeout once enough fetches have happened."""
        if self.time_out_after is not None and len(self.fetches) > self.time_out_after:
            raise FakeTimeOut("DPY-4011: the database or network closed the connection")

    def handle(self, sql: str, params: dict):
        """Answer a dictionary listing, a metadata request or a scripted SELECT."""
        upper = sql.upper()

        if "ALL_OBJECTS" in upper:
            return self._catalogue(params)

        if "SET_TRANSFORM_PARAM" in upper:
            name = params.get("p_name")
            if name is not None:
                self.ddl.transform_params[str(name)] = params.get("p_value")
            return [], None

        if "SYS_CONTEXT" in upper and ("SESSION_USER" in upper or "CURRENT_SCHEMA" in upper):
            return [(self.ddl.current_schema,)], [("SCHEMA",)]

        if "DBMS_METADATA.GET_DEPENDENT_DDL" in upper:
            return self._dependent(params)

        if "DBMS_METADATA.GET_DDL" in upper:
            text = self.ddl.ddl_for(
                str(params.get("object_type")),
                str(params.get("name")),
                str(params.get("schema")),
            )
            return [(text,)], [("DDL",)]

        if upper.strip().startswith("SET TRANSACTION"):
            if self.fail_preamble:
                raise FakeOracleError(1703, "ORA-01703: invalid SET TRANSACTION option")
            return [], None

        if self.error is not None:
            raise self.error

        description = [(name,) for name in self.columns] if self.columns else None
        return list(self.query_rows), description

    def _dependent(self, params: dict):
        object_type = str(params.get("object_type")).upper()
        name = str(params.get("name"))
        schema = str(params.get("schema"))
        if object_type == "OBJECT_GRANT":
            text = self.ddl.grant_for(name, schema)
        else:
            text = self.ddl.dependent_for(object_type, name, schema)
        if text is None:
            return [], [("DDL",)]
        return [(text,)], [("DDL",)]

    def _catalogue(self, params: dict):
        owner = (params.get("owner") or "").upper()
        object_type = (params.get("object_type") or "").upper()
        pattern = (params.get("name_pattern") or "").upper()
        limit = params.get("row_cap")

        rows = []
        for obj in self.objects:
            if owner and obj["owner"].upper() != owner:
                continue
            if object_type and obj["type"].upper() != object_type:
                continue
            if pattern and not _like(obj["name"].upper(), pattern):
                continue
            rows.append(
                (
                    obj["owner"],
                    obj["name"],
                    obj["type"],
                    obj["status"],
                    obj["last_ddl_time"],
                )
            )

        rows.sort(key=lambda r: (r[0], r[1]))
        if limit is not None:
            rows = rows[: int(limit)]

        description = [
            ("OWNER",),
            ("OBJECT_NAME",),
            ("OBJECT_TYPE",),
            ("STATUS",),
            ("LAST_DDL_TIME",),
        ]
        return rows, description


class FakeTimeOut(Exception):
    """Stands in for the driver's per-call timeout."""


class FakeOracleError(Exception):
    """Stands in for an ORA- error the database reported."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.args = (FakeOracleErrorDetail(code, message),)

    @property
    def code(self):
        return self.args[0].code

    @property
    def message(self):
        return self.args[0].message


class FakeOracleErrorDetail:
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message

    def __str__(self):
        return self.message


def _like(value: str, pattern: str) -> bool:
    """Oracle LIKE with % and _ wildcards."""
    regex = "".join(
        ".*" if ch == "%" else "." if ch == "_" else re.escape(ch) for ch in pattern
    )
    return re.fullmatch(regex, value) is not None

def sample_objects() -> list[dict]:
    return [
        {
            "owner": "PKP",
            "name": "TICKETS",
            "type": "TABLE",
            "status": "VALID",
            "last_ddl_time": datetime(2026, 3, 4, 9, 15, 0),
        },
        {
            "owner": "PKP",
            "name": "PKG_TICKETS",
            "type": "PACKAGE",
            "status": "INVALID",
            "last_ddl_time": datetime(2026, 5, 20, 14, 2, 11),
        },
        {
            "owner": "PKP",
            "name": "PKG_TICKETS",
            "type": "PACKAGE BODY",
            "status": "VALID",
            "last_ddl_time": datetime(2026, 5, 21, 8, 0, 0),
        },
        {
            "owner": "PKP",
            "name": "V_TICKET_SUMMARY",
            "type": "VIEW",
            "status": "VALID",
            "last_ddl_time": datetime(2026, 1, 2, 3, 4, 5),
        },
        {
            "owner": "HR",
            "name": "EMPLOYEES",
            "type": "TABLE",
            "status": "VALID",
            "last_ddl_time": datetime(2025, 12, 31, 23, 59, 59),
        },
    ]
