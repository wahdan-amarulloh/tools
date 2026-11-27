"""Connecting to the Dev Database in Thick mode.

Thick mode is not a preference: Thin mode stops at Oracle 12.1 and this database
is 11g, and the 21c client library drops 11g as well, so the 19c client library
is what makes the connection possible at all.

Every failure here is turned into a plain-language message that names the cause,
because the fix is different for each one.
"""

from __future__ import annotations

import os

import oracledb

from .config import Settings


class StartupError(Exception):
    """The server cannot start; the message says what to fix."""


_ALREADY_INITIALISED = False


def initialise_client(settings: Settings) -> None:
    """Put the driver into Thick mode using the 19c client library."""
    global _ALREADY_INITIALISED
    if _ALREADY_INITIALISED:
        return

    try:
        oracledb.init_oracle_client(lib_dir=_library_directory(settings.client_library))
    except Exception as exc:  # noqa: BLE001 - the driver raises DatabaseError
        message = str(exc)
        if "already initiali" in message.lower() or not oracledb.is_thin_mode():
            # Another import in this process already put the driver in Thick
            # mode; that is the state we wanted, not a failure.
            _ALREADY_INITIALISED = True
            return
        raise StartupError(_explain_client_failure(message, settings.client_library)) from exc

    if not oracledb.is_thin_mode():
        _ALREADY_INITIALISED = True


def _library_directory(location: str) -> str:
    """Accept either the client library folder or the path to one of its DLLs."""
    if os.path.isfile(location):
        return os.path.dirname(location)
    return location


def _explain_client_failure(message: str, location: str) -> str:
    lowered = message.lower()

    if "wrong architecture" in lowered or "not the correct architecture" in lowered:
        return (
            "The Oracle client library at "
            f"{location} is the wrong bitness for this Python interpreter. "
            "Install the 19c client library matching the interpreter (both 64-bit, or both 32-bit), "
            "then start the server again."
        )

    if "cannot locate" in lowered or "dpi-1047" in lowered or "dpi-1050" in lowered:
        return (
            "The Oracle client library (19c) could not be found at "
            f"{location}. Install the 19c client library and set ORACLE_DEV_CLIENT_LIB to the folder "
            "that contains oci.dll, then start the server again."
        )

    return (
        "The Oracle client library at "
        f"{location} could not be loaded: {message}"
    )


_NOT_REACHABLE = (
    "The Dev Database is not reachable at the connect descriptor '{dsn}'. "
    "Check that the host is up and the listener is running, then start the server again."
)

_CONNECT_FAILURES: tuple[tuple[tuple[int, ...], tuple[str, ...], str], ...] = (
    (
        (12541,),
        ("ORA-12541",),
        "The Dev Database is not reachable: nothing is listening at the connect descriptor "
        "'{dsn}'. Check the host and port, then start the server again.",
    ),
    (
        (12514,),
        ("ORA-12514",),
        "The Dev Database at '{dsn}' does not know the service name in the connect descriptor. "
        "Check whether the descriptor names the right SID or service, then start again.",
    ),
    (
        (12170,),
        ("ORA-12170",),
        "The Dev Database at '{dsn}' did not answer in time. Check that the host is up and "
        "reachable, then start the server again.",
    ),
    (
        (1017,),
        ("ORA-01017",),
        "The Dev Database rejected the Dev Account name or password. Check ORACLE_DEV_USER and "
        "ORACLE_DEV_PASSWORD, then start the server again.",
    ),
    ((12545, 12543, 12560), ("TNS-", "DPY-6005"), _NOT_REACHABLE),
)


def _explain_connect_failure(exc: Exception, settings: Settings) -> str:
    message = str(exc)
    code = _error_code(exc)

    for codes, markers, template in _CONNECT_FAILURES:
        if code in codes or any(marker in message for marker in markers):
            return template.format(dsn=settings.dsn)

    return f"Could not connect to the Dev Database at '{settings.dsn}': {message}"


def error_code_of(exc: Exception) -> int | None:
    """The ORA- number behind a driver exception, wherever the driver put it.

    The driver reports the code on the exception itself in some paths and on the
    first argument in others, so both are checked rather than assuming one shape.
    """
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    args = getattr(exc, "args", ())
    if not args:
        return None
    first = args[0]
    code = getattr(first, "code", None)
    if isinstance(code, int):
        return code
    return None


def _error_code(exc: Exception) -> int | None:
    return error_code_of(exc)


def connect(settings: Settings):
    """Open the single connection this server will use.

    Raises:
        StartupError: with a message that names what is wrong.
    """
    initialise_client(settings)
    try:
        return oracledb.connect(
            user=settings.user,
            password=settings.password,
            dsn=settings.dsn,
        )
    except Exception as exc:  # noqa: BLE001
        raise StartupError(_explain_connect_failure(exc, settings)) from exc
