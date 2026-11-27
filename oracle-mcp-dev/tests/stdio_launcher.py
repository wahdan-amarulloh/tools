"""Launcher for the stdio round-trip test.

Starts the real server over stdio with the stand-in database, so the transport
path is exercised without an Oracle client library. Run as a module, not a script.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fake_database import FakeConnection, FakeDdl, sample_objects  # noqa: E402
from oracle_dev_mcp.server import build_server  # noqa: E402

DDL = FakeDdl(
    objects={
        ("PKP", "TABLE", "TICKETS"): (
            '  CREATE TABLE "PKP"."TICKETS" (\n'
            '    "TICKET_ID" NUMBER(10,0) NOT NULL ENABLE,\n'
            '    CONSTRAINT "PK_TICKETS" PRIMARY KEY ("TICKET_ID")\n  )'
        ),
        ("PKP", "PACKAGE", "PKG_TICKETS"): (
            '  CREATE OR REPLACE PACKAGE "PKP"."PKG_TICKETS" AS\n'
            "    PROCEDURE open_ticket(p_title IN VARCHAR2);\n  END PKG_TICKETS;"
        ),
        ("PKP", "PACKAGE_BODY", "PKG_TICKETS"): (
            '  CREATE OR REPLACE PACKAGE BODY "PKP"."PKG_TICKETS" AS\n'
            "    PROCEDURE open_ticket(p_title IN VARCHAR2) IS\n    BEGIN\n      NULL;\n"
            "    END open_ticket;\n  END PKG_TICKETS;"
        ),
    },
    dependents={
        ("PKP", "INDEX", "TICKETS"): (
            '  CREATE INDEX "PKP"."IX_TICKETS_STATUS" ON "PKP"."TICKETS" ("STATUS")'
        ),
    },
)

if __name__ == "__main__":
    build_server(connect=lambda: FakeConnection(sample_objects(), ddl=DDL)).run()
