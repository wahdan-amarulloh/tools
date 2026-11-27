"""get DDL: one Object's current definition, returned as text and nothing else.

Everything goes through the Tool call seam: an Object type and name in, a payload
out, and the stand-in's record of what the metadata facility was asked for.
"""

from __future__ import annotations

import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from oracle_dev_mcp.audit import AuditLog
from oracle_dev_mcp.server import build_server

from fake_database import FakeConnection, FakeDdl, sample_objects

TABLE_DDL = """  CREATE TABLE "PKP"."TICKETS" (
    "TICKET_ID" NUMBER(10,0) NOT NULL ENABLE,
    "TITLE" VARCHAR2(200 CHAR) NOT NULL ENABLE,
    "STATUS" VARCHAR2(20 CHAR),
    CONSTRAINT "PK_TICKETS" PRIMARY KEY ("TICKET_ID")
      USING INDEX PCTFREE 10
  )"""

INDEX_DDL = """  CREATE INDEX "PKP"."IX_TICKETS_STATUS" ON "PKP"."TICKETS" ("STATUS")"""

COMMENT_DDL = """  COMMENT ON TABLE "PKP"."TICKETS" IS 'One row per ticket'"""

GRANT_DDL = """  GRANT SELECT ON "PKP"."TICKETS" TO "REPORTING\""""

PACKAGE_SPEC = """  CREATE OR REPLACE PACKAGE "PKP"."PKG_TICKETS" AS
    PROCEDURE open_ticket(p_title IN VARCHAR2);
  END PKG_TICKETS;"""

PACKAGE_BODY = """  CREATE OR REPLACE PACKAGE BODY "PKP"."PKG_TICKETS" AS
    PROCEDURE open_ticket(p_title IN VARCHAR2) IS
    BEGIN
      NULL;
    END open_ticket;
  END PKG_TICKETS;"""

TYPE_SPEC = """  CREATE OR REPLACE TYPE "PKP"."TICKET_ROW" AS OBJECT (
    ticket_id NUMBER,
    title VARCHAR2(200)
  );"""

TYPE_BODY = """  CREATE OR REPLACE TYPE BODY "PKP"."TICKET_ROW" AS
    MEMBER PROCEDURE show IS
    BEGIN
      NULL;
    END;
  END;"""

VIEW_DDL = """  CREATE OR REPLACE FORCE VIEW "PKP"."V_TICKET_SUMMARY" ("STATUS", "TOTAL") AS
  SELECT status, COUNT(*) total FROM tickets GROUP BY status"""


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def unwrap(result):
    return result.structured_content


def ddl_connection(**overrides):
    ddl = FakeDdl(
        objects={
            ("PKP", "TABLE", "TICKETS"): TABLE_DDL,
            ("PKP", "PACKAGE", "PKG_TICKETS"): PACKAGE_SPEC,
            ("PKP", "PACKAGE_BODY", "PKG_TICKETS"): PACKAGE_BODY,
            ("PKP", "TYPE", "TICKET_ROW"): TYPE_SPEC,
            ("PKP", "TYPE_BODY", "TICKET_ROW"): TYPE_BODY,
            ("PKP", "VIEW", "V_TICKET_SUMMARY"): VIEW_DDL,
        },
        dependents={
            ("PKP", "INDEX", "TICKETS"): INDEX_DDL,
            ("PKP", "COMMENT", "TICKETS"): COMMENT_DDL,
        },
        grants={("PKP", "TICKETS"): GRANT_DDL},
        **overrides,
    )
    return FakeConnection(sample_objects(), ddl=ddl)


def server_over(connection):
    return build_server(
        connect=lambda: connection,
        warn=lambda _: None,
        audit=AuditLog(warn=lambda _: None),
    )


def ddl_of(**arguments):
    connection = ddl_connection()
    payload = unwrap(call(server_over(connection), "get_ddl", arguments))
    return connection, payload["ddl"]


def test_a_table_returns_its_ddl_with_constraints():
    _connection, text = ddl_of(object_type="table", object_name="TICKETS")

    assert 'CREATE TABLE "PKP"."TICKETS"' in text
    assert 'CONSTRAINT "PK_TICKETS" PRIMARY KEY ("TICKET_ID")' in text


def test_constraints_are_asked_for_inline_not_as_separate_alters():
    connection, _text = ddl_of(object_type="table", object_name="TICKETS")

    params = connection.ddl.transform_params
    assert params["CONSTRAINTS"] == "TRUE"
    assert params["CONSTRAINTS_AS_ALTER"] == "FALSE"


def test_a_table_includes_its_indexes_and_comments_by_default():
    _connection, text = ddl_of(object_type="table", object_name="TICKETS")

    assert 'CREATE INDEX "PKP"."IX_TICKETS_STATUS"' in text
    assert "COMMENT ON TABLE" in text


def test_dependents_can_be_turned_off():
    _connection, text = ddl_of(object_type="table", object_name="TICKETS", include_dependents=False)

    assert 'CREATE TABLE "PKP"."TICKETS"' in text
    assert "IX_TICKETS_STATUS" not in text
    assert "COMMENT ON TABLE" not in text


def test_grants_are_left_out_unless_asked_for():
    _connection, text = ddl_of(object_type="table", object_name="TICKETS")

    assert "GRANT SELECT" not in text


def test_grants_are_included_when_the_caller_asks():
    _connection, text = ddl_of(object_type="table", object_name="TICKETS", include_grants=True)

    assert 'GRANT SELECT ON "PKP"."TICKETS" TO "REPORTING"' in text


def test_asking_for_grants_on_an_object_that_has_none_is_not_an_error():
    ddl = FakeDdl(objects={("PKP", "TABLE", "TICKETS"): TABLE_DDL}, grants={})
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(
            server_over(connection),
            "get_ddl",
            {"object_type": "table", "object_name": "TICKETS", "include_grants": True},
        )
    )

    assert "GRANT" not in payload["ddl"]
    assert payload["ddl"].rstrip().endswith(";")


def test_a_package_returns_specification_and_body_together():
    _connection, text = ddl_of(object_type="package", object_name="PKG_TICKETS")

    assert "PACKAGE" in text and "PROCEDURE open_ticket(p_title IN VARCHAR2);" in text
    assert "PACKAGE BODY" in text
    assert text.index("PACKAGE ") < text.index("PACKAGE BODY")


def test_a_type_returns_specification_and_body_together():
    _connection, text = ddl_of(object_type="type", object_name="TICKET_ROW")

    assert 'CREATE OR REPLACE TYPE "PKP"."TICKET_ROW" AS OBJECT' in text
    assert "TYPE BODY" in text
    assert text.index("AS OBJECT") < text.index("TYPE BODY")


def test_any_other_object_type_returns_its_own_ddl():
    _connection, text = ddl_of(object_type="view", object_name="V_TICKET_SUMMARY")

    assert 'CREATE OR REPLACE FORCE VIEW "PKP"."V_TICKET_SUMMARY"' in text
    assert "INDEX" not in text


def test_output_is_pretty_printed_and_free_of_storage_or_segment_clauses():
    connection, _text = ddl_of(object_type="table", object_name="TICKETS")

    params = connection.ddl.transform_params
    assert params["PRETTY"] == "TRUE"
    assert params["SEGMENT_ATTRIBUTES"] == "FALSE"
    assert params["STORAGE"] == "FALSE"
    assert params["TABLESPACE"] == "FALSE"


def test_output_ends_with_a_statement_terminator():
    """The metadata facility may or may not add it; the Tool guarantees it."""
    _connection, text = ddl_of(object_type="table", object_name="TICKETS")

    assert text.rstrip().endswith(";")


def test_a_package_ends_on_the_plsql_terminator():
    """A PL/SQL unit is run by a script, which needs ``/``, not ``;``."""
    _connection, text = ddl_of(object_type="package", object_name="PKG_TICKETS")

    assert text.rstrip().endswith("/")
    assert not text.rstrip().endswith("/;")


def test_a_type_ends_on_the_plsql_terminator_when_it_has_a_body():
    ddl = FakeDdl(
        objects={
            ("PKP", "TYPE", "TICKET_ROW"): TYPE_SPEC,
            ("PKP", "TYPE_BODY", "TICKET_ROW"): TYPE_BODY,
        },
        current_schema="PKP",
    )
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "type", "object_name": "TICKET_ROW"})
    )

    assert "TYPE BODY" in payload["ddl"]
    assert payload["ddl"].rstrip().endswith("/")


def test_a_plain_type_without_a_body_ends_on_the_sql_terminator():
    """CREATE TYPE ... AS OBJECT (...) is SQL; only a type body is PL/SQL."""
    ddl = FakeDdl(objects={("PKP", "TYPE", "TICKET_ROW"): TYPE_SPEC})
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "type", "object_name": "TICKET_ROW"})
    )

    assert payload["ddl"].rstrip().endswith(";")


def test_a_trailing_terminator_written_by_the_metadata_facility_does_not_double():
    """SQLTERMINATOR writes a terminator into the text; the join adds exactly one."""
    ddl = FakeDdl(
        objects={
            ("PKP", "PACKAGE", "PKG_TICKETS"): PACKAGE_SPEC + "\n/",
            ("PKP", "PACKAGE_BODY", "PKG_TICKETS"): PACKAGE_BODY + "\n/",
        },
        current_schema="PKP",
    )
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "package", "object_name": "PKG_TICKETS"})
    )

    assert payload["ddl"].count("/") == 1
    assert payload["ddl"].rstrip().endswith("/")


def test_dependents_are_fetched_only_for_a_table():
    """Only a table has indexes and comments; asking for a view's is not honest."""
    connection, _text = ddl_of(object_type="view", object_name="V_TICKET_SUMMARY")

    dependents = [
        request for request in connection.ddl.requests if request[0] == "GET_DEPENDENT_DDL"
    ]
    assert dependents == []


def test_a_table_with_no_dependents_of_a_kind_is_not_an_error():
    ddl = FakeDdl(objects={("PKP", "TABLE", "TICKETS"): TABLE_DDL}, dependents={})
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "table", "object_name": "TICKETS"})
    )

    assert 'CREATE TABLE "PKP"."TICKETS"' in payload["ddl"]
    assert payload["ddl"].rstrip().endswith(";")


def test_a_quoted_mixed_case_name_is_taken_exactly_as_written():
    """A quoted identifier is case-sensitive; upper-casing it would look for the wrong Object."""
    ddl = FakeDdl(objects={("PKP", "TABLE", "MixedCase"): TABLE_DDL})
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "table", "object_name": '"MixedCase"'})
    )

    assert any(request[2] == "MixedCase" for request in connection.ddl.requests)
    assert "CREATE TABLE" in payload["ddl"]


def test_the_owner_defaults_to_the_connected_account():
    connection, _text = ddl_of(object_type="table", object_name="TICKETS")

    _fn, _type, _name, schema = connection.ddl.requests[-1]
    assert schema == "PKP"


def test_the_owner_can_be_overridden():
    connection = ddl_connection()
    connection.ddl.objects[("HR", "TABLE", "TICKETS")] = TABLE_DDL
    payload = unwrap(
        call(
            server_over(connection),
            "get_ddl",
            {"object_type": "table", "object_name": "TICKETS", "owner": "hr"},
        )
    )

    schemas = {request[3] for request in connection.ddl.requests}
    assert schemas == {"HR"}
    assert 'CREATE TABLE "PKP"."TICKETS"' in payload["ddl"]


def test_the_name_is_spelled_the_way_the_dictionary_spells_it():
    connection = ddl_connection()
    _ = call(server_over(connection), "get_ddl", {"object_type": "table", "object_name": "TICKETS"})

    # The name is upper-cased like the dictionary stores it, not echoed as typed.
    assert any(request[2] == "TICKETS" for request in connection.ddl.requests)


def test_a_type_with_no_body_returns_just_its_specification():
    """A plain object type legitimately has no body; that is not a failure."""
    ddl = FakeDdl(
        objects={("PKP", "TYPE", "TICKET_ROW"): TYPE_SPEC},
        current_schema="PKP",
    )
    connection = FakeConnection(sample_objects(), ddl=ddl)

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "type", "object_name": "TICKET_ROW"})
    )

    assert "AS OBJECT" in payload["ddl"]
    assert "TYPE BODY" not in payload["ddl"]
    assert payload["ddl"].rstrip().endswith(";")


def test_a_package_whose_body_is_missing_fails_rather_than_returning_half():
    ddl = FakeDdl(objects={("PKP", "PACKAGE", "PKG_TICKETS"): PACKAGE_SPEC})
    connection = FakeConnection(sample_objects(), ddl=ddl)

    with pytest.raises(ToolError) as half:
        call(
            server_over(connection),
            "get_ddl",
            {"object_type": "package", "object_name": "PKG_TICKETS"},
        )

    assert "package body" in str(half.value).lower()


def test_a_lob_definition_is_read_as_text():
    """The real driver returns CLOB, which arrives as a LOB, not a str."""

    class Lob:
        def __init__(self, text: str):
            self._text = text

        def read(self) -> str:
            return self._text

    ddl = FakeDdl(objects={("PKP", "VIEW", "V_TICKET_SUMMARY"): VIEW_DDL})
    connection = FakeConnection(sample_objects(), ddl=ddl)
    original_handle = connection.handle

    def handle(sql: str, params: dict):
        rows, description = original_handle(sql, params)
        if "DBMS_METADATA" not in sql.upper():
            return rows, description
        return [(Lob(row[0]) if row and row[0] is not None else None,) for row in rows or []], description

    connection.handle = handle

    payload = unwrap(
        call(server_over(connection), "get_ddl", {"object_type": "view", "object_name": "V_TICKET_SUMMARY"})
    )

    assert 'CREATE OR REPLACE FORCE VIEW "PKP"."V_TICKET_SUMMARY"' in payload["ddl"]


def test_an_unknown_object_fails_with_a_message_the_caller_can_act_on():
    connection = ddl_connection()
    server = server_over(connection)

    with pytest.raises(ToolError) as missing:
        call(server, "get_ddl", {"object_type": "table", "object_name": "NOPE"})

    text = str(missing.value)
    assert "NOPE" in text
    assert "can see" in text
    assert "list_objects" in text


def test_an_object_the_account_cannot_see_fails_the_same_way():
    """ORA-31603 is the database's way of saying it is not there for this account."""
    connection = ddl_connection()
    server = server_over(connection)

    with pytest.raises(ToolError) as missing:
        call(server, "get_ddl", {"object_type": "table", "object_name": "SECRETS"})

    assert "SECRETS" in str(missing.value)


def test_the_result_is_text_only_and_no_file_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    _connection, text = ddl_of(object_type="table", object_name="TICKETS")

    assert isinstance(text, str) and "CREATE TABLE" in text
    # The Audit Log lives under appdata; nothing else may appear in the workspace.
    workspace = [
        path
        for path in tmp_path.iterdir()
        if path.name != "appdata"
    ]
    assert workspace == []


def test_the_payload_carries_the_ddl_and_nothing_resembling_a_path():
    connection = ddl_connection()
    payload = unwrap(call(server_over(connection), "get_ddl", {"object_type": "view", "object_name": "V_TICKET_SUMMARY"}))

    assert set(payload) == {"ddl"}
    assert ".sql" not in payload["ddl"]
    assert "\\\\" not in payload["ddl"]
