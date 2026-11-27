"""Startup failures must name the cause in plain language.

These go through `Settings.from_environment` and `connect`, the two public entry
points a startup uses. No Tool is involved: the point is that the process cannot
start at all, so the caller never gets a result.
"""

from __future__ import annotations

import oracledb
import pytest

from oracle_dev_mcp.config import ConfigurationError, Settings
from oracle_dev_mcp.connection import StartupError, connect

GOOD_ENV = {
    "ORACLE_DEV_USER": "pkp",
    "ORACLE_DEV_PASSWORD": "secret",
    "ORACLE_DEV_DSN": "dbhost:1521:PKPDEV",
    "ORACLE_DEV_CLIENT_LIB": r"C:\oracle\instantclient_19_25",
}


def settings() -> Settings:
    return Settings.from_environment(GOOD_ENV)


def test_missing_configuration_names_each_variable():
    env = dict(GOOD_ENV)
    del env["ORACLE_DEV_DSN"]
    del env["ORACLE_DEV_CLIENT_LIB"]

    with pytest.raises(ConfigurationError) as caught:
        Settings.from_environment(env)

    message = str(caught.value)
    assert "ORACLE_DEV_DSN" in message
    assert "ORACLE_DEV_CLIENT_LIB" in message
    assert "ORACLE_DEV_USER" not in message


def test_missing_client_library_names_the_location(monkeypatch):
    def missing(lib_dir=None):
        raise oracledb.DatabaseError(
            'DPI-1047: Cannot locate a 64-bit Oracle Client library: "The specified module could not be found"'
        )

    monkeypatch.setattr(oracledb, "init_oracle_client", missing)

    with pytest.raises(StartupError) as caught:
        connect(settings())

    message = str(caught.value)
    assert r"C:\oracle\instantclient_19_25" in message
    assert "19c" in message
    assert "could not be found" in message.lower()


def test_bitness_mismatch_names_the_cause(monkeypatch):
    def wrong_bitness(lib_dir=None):
        raise oracledb.DatabaseError(
            "DPI-1047: Cannot locate a 64-bit Oracle Client library: wrong architecture"
        )

    monkeypatch.setattr(oracledb, "init_oracle_client", wrong_bitness)

    with pytest.raises(StartupError) as caught:
        connect(settings())

    message = str(caught.value).lower()
    assert "bitness" in message or "architecture" in message
    assert "64-bit" in message


def test_unreachable_database_names_the_descriptor(monkeypatch):
    monkeypatch.setattr(oracledb, "init_oracle_client", lambda lib_dir=None: None)

    def unreachable(**kwargs):
        raise oracledb.OperationalError("DPY-6005: cannot connect to database (CONNECTION_ID=abc)")

    monkeypatch.setattr(oracledb, "connect", unreachable)

    with pytest.raises(StartupError) as caught:
        connect(settings())

    message = str(caught.value)
    assert "dbhost:1521:PKPDEV" in message
    assert "not reachable" in message.lower()


def test_bad_credentials_are_named_as_such(monkeypatch):
    monkeypatch.setattr(oracledb, "init_oracle_client", lambda lib_dir=None: None)

    def rejected(**kwargs):
        raise oracledb.DatabaseError("ORA-01017: invalid username/password; logon denied")

    monkeypatch.setattr(oracledb, "connect", rejected)

    with pytest.raises(StartupError) as caught:
        connect(settings())

    message = str(caught.value).lower()
    assert "account name" in message
    assert "password" in message
    assert "secret" not in message


def test_failure_message_never_contains_the_password(monkeypatch):
    monkeypatch.setattr(oracledb, "init_oracle_client", lambda lib_dir=None: None)

    def unreachable(**kwargs):
        raise oracledb.OperationalError("DPY-6005: cannot connect to database")

    monkeypatch.setattr(oracledb, "connect", unreachable)

    with pytest.raises(StartupError) as caught:
        connect(settings())

    assert "secret" not in str(caught.value)
