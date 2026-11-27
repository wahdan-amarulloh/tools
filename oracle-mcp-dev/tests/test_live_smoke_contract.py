"""The live smoke checks must stay honest even when nobody runs them.

The checks themselves need the Dev Database, so on most machines they never
execute. What is still checkable without a database is the promise they make:
the SQL they submit touches nothing but the single-row dummy table, every one of
those statements passes the Guard, and the checks are kept out of the default
suite and documented. That is what this file asserts.

The judgement this cannot make — whether the checks pass against the real
database — is theirs to make when they run them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from live.smoke_sql import (
    ALL_SQL,
    OVERRIDE_VARIABLES,
    ROW_LIMIT_GENERATED,
    ROW_LIMIT_SQL,
    ROW_LIMIT_UNDER_TEST,
    SLOW_SQL,
    application_tables_used,
    table_references,
)

from oracle_dev_mcp.guard import guard_refusal

PROJECT = Path(__file__).resolve().parent.parent
PYPROJECT = PROJECT / "pyproject.toml"
GUIDE = PROJECT / "README.md"


@pytest.fixture(scope="module")
def guide() -> str:
    assert GUIDE.is_file(), f"the setup guide is missing: {GUIDE}"
    return GUIDE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pyproject() -> str:
    assert PYPROJECT.is_file(), f"pyproject.toml is missing: {PYPROJECT}"
    return PYPROJECT.read_text(encoding="utf-8")


def test_every_smoke_statement_reads_only_the_single_row_dummy_table():
    # No application data is needed for these checks, and none may be read.
    assert application_tables_used() == set()


def test_every_smoke_statement_passes_the_guard():
    for sql in ALL_SQL:
        refusal = guard_refusal(sql)
        assert refusal is None, f"the Guard would refuse live check SQL {sql!r}: {refusal.reason}"


def test_the_row_generator_produces_more_rows_than_the_limit_demonstrates():
    # The row-limit check only means something if the query would return more
    # rows than the limit it is capped at.
    assert ROW_LIMIT_UNDER_TEST < ROW_LIMIT_GENERATED
    assert f"LEVEL <= {ROW_LIMIT_GENERATED}" in ROW_LIMIT_SQL


def test_the_slow_statement_is_built_from_the_dummy_table_by_itself():
    assert table_references(SLOW_SQL) == {"dual"}
    # A cartesian product of row generators is what makes it slow; without the
    # second generator the count would answer instantly and prove nothing.
    assert SLOW_SQL.count("CONNECT BY LEVEL") == 2


def test_the_table_parser_sees_a_table_listed_after_a_comma():
    # The claim these checks rest on is "reads nothing but dual", so the parser
    # behind it has to see every source in a FROM list, not just the first.
    assert table_references("SELECT * FROM dual, secret_tbl") == {"dual", "secret_tbl"}
    assert table_references("SELECT * FROM dual d, app.tickets t WHERE d.x = t.y") == {
        "dual",
        "app.tickets",
    }


def test_the_table_parser_sees_an_inline_views_sources():
    assert table_references("SELECT * FROM (SELECT 1 FROM dual) v") == {"dual"}
    assert table_references("SELECT * FROM (SELECT 1 FROM secrets) v") == {"secrets"}


def test_the_table_parser_sees_a_joined_table():
    assert table_references("SELECT * FROM dual d JOIN secrets s ON 1 = 1") == {
        "dual",
        "secrets",
    }


def test_the_table_parser_does_not_treat_a_clause_word_as_a_table():
    assert table_references("SELECT * FROM dual WHERE x = 1") == {"dual"}
    assert table_references("SELECT 1 FROM dual CONNECT BY LEVEL <= 5") == {"dual"}


def test_live_checks_are_excluded_from_the_default_suite_and_marked(pyproject):
    assert "not live" in pyproject, "the default run must not collect the live checks"
    assert "live:" in pyproject, "the live marker must be registered"


def test_guide_documents_the_live_checks_and_the_descriptor_they_need(guide):
    lowered = guide.lower()
    assert "live smoke" in lowered
    assert "-m live" in lowered or "-m 'live'" in lowered
    assert "tests/live" in guide
    # Running them needs the connect descriptor supplied by the developer.
    assert "descriptor" in lowered
    # And the 19c client library, proven there rather than in a unit test.
    assert "19c" in guide
    # Synthetic rows and the dummy table, so no application data is needed.
    assert "dual" in lowered
    assert "synthetic" in lowered
    # On demand and read-only.
    assert "on demand" in lowered
    assert "read-only" in lowered
    # The known Objects can be named instead of discovered.
    for name in OVERRIDE_VARIABLES:
        assert name in guide, f"{name} is not documented"
