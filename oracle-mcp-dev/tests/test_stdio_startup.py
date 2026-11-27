"""Process entry point: what a startup failure looks like to whoever launched it."""

from __future__ import annotations

import oracledb
import pytest

from oracle_dev_mcp.__main__ import main

GOOD_ENV = {
    "ORACLE_DEV_USER": "pkp",
    "ORACLE_DEV_PASSWORD": "secret",
    "ORACLE_DEV_DSN": "dbhost:1521:PKPDEV",
    "ORACLE_DEV_CLIENT_LIB": r"C:\oracle\instantclient_19_25",
}


def test_missing_configuration_exits_non_zero_with_a_plain_message(monkeypatch, capsys):
    for name in GOOD_ENV:
        monkeypatch.delenv(name, raising=False)

    code = main()

    assert code != 0
    err = capsys.readouterr().err
    assert "cannot start" in err.lower()
    assert "ORACLE_DEV_USER" in err


def test_missing_client_library_exits_non_zero_naming_it(monkeypatch, capsys):
    for name, value in GOOD_ENV.items():
        monkeypatch.setenv(name, value)

    def missing(lib_dir=None):
        raise oracledb.DatabaseError("DPI-1047: Cannot locate a 64-bit Oracle Client library")

    monkeypatch.setattr(oracledb, "init_oracle_client", missing)

    code = main()

    assert code != 0
    err = capsys.readouterr().err
    assert "19c" in err
    assert r"C:\oracle\instantclient_19_25" in err
    assert "secret" not in err
