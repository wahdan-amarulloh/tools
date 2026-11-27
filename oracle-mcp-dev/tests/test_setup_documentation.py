"""The setup guide must stay true to the code it describes.

The seam here is the guide itself: a developer who has never seen this server
reads README.md and nothing else. So the guide is checked against the two public
startup entry points — ``Settings.from_environment`` and ``connect`` — by
producing each real startup failure and requiring its own words to appear in the
guide. If a message is reworded, this test fails until the guide follows, which
is the only way a failure table can stay honest.

The judgement the test cannot make is whether the steps are followable; that is
what ticket 08's live smoke check covers.
"""

from __future__ import annotations

from pathlib import Path

import oracledb
import pytest

from oracle_dev_mcp.config import ConfigurationError, Settings
from oracle_dev_mcp.connection import StartupError, connect

GUIDE = Path(__file__).resolve().parent.parent / "README.md"

#: The example values the guide must use too, so a quoted failure message is the
#: message a reader would actually see with their own values substituted.
GOOD_ENV = {
    "ORACLE_DEV_USER": "pkp",
    "ORACLE_DEV_PASSWORD": "placeholder-password",
    "ORACLE_DEV_DSN": "dbhost.example:1521/PKPDEV",
    "ORACLE_DEV_CLIENT_LIB": r"C:\oracle\instantclient_19_25",
}

#: The environment variables, with what the guide must show beside each one.
VARIABLES = (
    "ORACLE_DEV_USER",
    "ORACLE_DEV_PASSWORD",
    "ORACLE_DEV_DSN",
    "ORACLE_DEV_CLIENT_LIB",
)


@pytest.fixture(scope="module")
def guide() -> str:
    assert GUIDE.is_file(), f"the setup guide is missing: {GUIDE}"
    return GUIDE.read_text(encoding="utf-8")


def startup_message(monkeypatch, *, client_failure: str | None = None, connect_failure: str | None = None) -> str:
    """Run a real startup attempt and return the message it would print."""
    for name, value in GOOD_ENV.items():
        monkeypatch.setenv(name, value)

    if client_failure is not None:
        def fail(lib_dir=None):
            raise oracledb.DatabaseError(client_failure)

        monkeypatch.setattr(oracledb, "init_oracle_client", fail)
    else:
        monkeypatch.setattr(oracledb, "init_oracle_client", lambda lib_dir=None: None)

    if connect_failure is not None:
        def reject(**kwargs):
            raise oracledb.OperationalError(connect_failure)

        monkeypatch.setattr(oracledb, "connect", reject)

    try:
        connect(Settings.from_environment())
    except StartupError as failure:
        return str(failure)
    raise AssertionError("this startup was expected to fail")


def test_guide_requires_the_19c_client_library_and_says_why(guide):
    assert "19c" in guide
    lowered = guide.lower()
    assert "thin mode" in lowered
    assert "12.1" in guide
    assert "11g" in lowered
    assert "21c" in lowered
    # An older library must be ruled out too, not just a newer one.
    assert "older" in lowered
    assert "18c" in lowered


def test_guide_shows_how_to_check_interpreter_and_library_bitness(guide):
    lowered = guide.lower()
    assert "bitness" in lowered or "32-bit" in lowered
    assert "64-bit" in lowered
    # How to check the interpreter.
    assert "maxsize" in lowered
    # How to check the library. The PE machine field is the only place the
    # architecture is recorded, so the command must read that, not a file path.
    assert "0x8664" in guide and "0x014C" in guide
    assert "ReadAllBytes" in guide


def test_guide_explains_both_sid_and_service_name_descriptors(guide):
    lowered = guide.lower()
    assert "sid" in lowered
    assert "service name" in lowered
    # The two accepted spellings of one descriptor.
    assert "1521" in guide
    assert "/" in guide and ":" in guide


def test_guide_lists_every_environment_variable(guide):
    for name in VARIABLES:
        assert name in guide, f"{name} is not documented"


def test_guide_examples_hold_no_real_secret(guide):
    # The password example is an obvious placeholder, and a registration may only
    # reference a variable by name — never carry a literal value.
    assert "<your-password>" in guide
    assert "placeholder-password" not in guide
    for line in guide.splitlines():
        if "ORACLE_DEV_PASSWORD" not in line:
            continue
        if "SetEnvironmentVariable" in line:
            assert "<your-password>" in line, f"example is not a placeholder: {line.strip()}"
        elif '"' in line:
            assert '"${' in line, f"registration carries a literal, not a variable name: {line.strip()}"


def test_guide_registers_instances_by_variable_name_never_by_value(guide):
    assert '"${ORACLE_DEV_USER}"' in guide
    assert '"${ORACLE_DEV_DSN}"' in guide
    lowered = guide.lower()
    assert "another environment" in lowered or "second instance" in lowered
    assert "no code change" in lowered or "without changing the code" in lowered


def test_guide_quotes_the_missing_configuration_message(guide, monkeypatch):
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ConfigurationError) as caught:
        Settings.from_environment()

    assert str(caught.value) in guide


def test_guide_quotes_the_missing_client_library_message(guide, monkeypatch):
    message = startup_message(
        monkeypatch,
        client_failure='DPI-1047: Cannot locate a 64-bit Oracle Client library: "The specified module could not be found"',
    )
    assert message in guide


def test_guide_quotes_the_generic_client_load_failure(guide, monkeypatch):
    # This branch appends the driver's own words, so only the fixed part can be
    # quoted; the variable tail is shown as a placeholder in the guide.
    message = startup_message(
        monkeypatch,
        client_failure="some client failure the guide does not predict",
    )
    prefix = message.split(": ")[0]
    assert "could not be loaded" in message
    assert prefix in guide
    assert "<the driver's own message>" in guide


def test_guide_prints_the_prefix_and_exit_codes(guide):
    # __main__ frames every startup failure with this prefix, so the guide must
    # show it; a quoted message alone would not match what a reader sees.
    assert "oracle-dev cannot start: " in guide
    assert "`2`" in guide
    assert "`3`" in guide


def test_guide_quotes_the_bitness_message(guide, monkeypatch):
    message = startup_message(
        monkeypatch,
        client_failure="DPI-1047: Cannot locate a 64-bit Oracle Client library: wrong architecture",
    )
    assert message in guide


def test_guide_quotes_the_unreachable_database_message(guide, monkeypatch):
    message = startup_message(monkeypatch, connect_failure="DPY-6005: cannot connect to database")
    assert message in guide


def test_guide_quotes_the_listener_and_service_name_messages(guide, monkeypatch):
    nothing_listening = startup_message(
        monkeypatch, connect_failure="ORA-12541: TNS:no listener"
    )
    assert nothing_listening in guide

    unknown_service = startup_message(
        monkeypatch, connect_failure="ORA-12514: TNS:listener does not currently know of service"
    )
    assert unknown_service in guide


def test_guide_quotes_the_timeout_and_credential_messages(guide, monkeypatch):
    timed_out = startup_message(monkeypatch, connect_failure="ORA-12170: TNS:Connect timeout occurred")
    assert timed_out in guide

    rejected = startup_message(
        monkeypatch, connect_failure="ORA-01017: invalid username/password; logon denied"
    )
    assert rejected in guide


def test_guide_states_the_residual_risk_and_its_migration(guide):
    lowered = guide.lower()
    assert "autonomous transaction" in lowered
    assert "user-defined function" in lowered or "user-defined functions" in lowered
    assert "read-only account" in lowered
    assert "configuration change" in lowered or "configuration-only change" in lowered
    assert "not verified read-only" in lowered
    # The guide must not claim the barriers are absolute; it must say plainly that
    # a read-only transaction does not stop this and the Guard cannot detect it.
    assert "does not stop it" in lowered
    assert "cannot reliably detect it" in lowered


def test_guide_names_the_three_tools(guide):
    for tool in ("list_objects", "run_query", "get_ddl"):
        assert tool in guide
