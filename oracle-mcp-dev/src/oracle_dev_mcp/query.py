"""run query: one accepted read, capped by rows and by time.

Oracle 11g has no row-limiting clause, and rewriting the caller's SQL to add one
would break queries whose columns share a name or that end in ``ORDER BY``. So the
cap goes where the driver already keeps one: the cursor's prefetch and array sizes
are set to the cap plus one, which stops the driver asking the database for more,
and closing the cursor cancels whatever is left in the pipeline. That one extra
row is also how truncation is noticed without counting the whole table.

The time limit is the driver's per-call timeout. When it fires the driver raises;
whatever was already fetched is kept and the reason is stated, so a slow query
still tells Claude how far it got.

Every accepted query runs in a read-only transaction and is rolled back, which is
a second barrier behind the Guard rather than a replacement for it. Whether that
transaction could be started is reported, never assumed.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any

from .connection import error_code_of
from .models import OracleError, QueryResult

DEFAULT_ROWS = 100
DEFAULT_SECONDS = 30
MAX_ROWS = 1_000
MAX_SECONDS = 60

#: How much of an oversized text or binary value survives, in characters.
VALUE_LIMIT = 4_000

#: Marker put into a shortened value so Claude can see it was cut.
SHORTENED = "... [shortened]"

#: How many rows to ask the driver for at a time.
FETCH_BATCH = 100

READ_ONLY_PREAMBLE = "SET TRANSACTION READ ONLY"

#: The three states `truncation_reason` may hold. "none" is stated, not omitted.
NO_TRUNCATION = "none"
ROW_LIMIT = "row_limit"
TIME_LIMIT = "time_limit"


def clamp_rows(requested: int | None) -> int:
    """The row limit that actually applies: defaulted, then brought into range."""
    if requested is None:
        return DEFAULT_ROWS
    return max(1, min(int(requested), MAX_ROWS))


def clamp_seconds(requested: int | float | None) -> int:
    """The time limit in seconds that actually applies."""
    if requested is None:
        return DEFAULT_SECONDS
    return max(1, min(int(requested), MAX_SECONDS))


def shorten(value: Any) -> Any:
    """Shorten one oversized value, leaving everything else untouched.

    Text and bytes over the threshold are cut and marked, so one wide row cannot
    consume the conversation. A binary value becomes a marked hex string: it is a
    preview, not a payload.
    """
    if isinstance(value, str):
        if len(value) <= VALUE_LIMIT:
            return value
        return value[:VALUE_LIMIT] + SHORTENED
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        # Hex costs two characters per byte, so the preview is half the budget.
        budget = VALUE_LIMIT // 2
        if len(raw) <= budget:
            return raw.hex()
        return raw[:budget].hex() + SHORTENED
    return value


def value_for_row(value: Any) -> Any:
    """One cell as it should appear in a row: dates as ISO text, wide values cut."""
    if isinstance(value, datetime | date):
        return _iso(value)
    return shorten(value)


def _iso(value) -> str:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return value.isoformat()


def run_query(
    connection,
    *,
    query: str,
    row_limit: int | None = None,
    time_limit: int | float | None = None,
) -> QueryResult:
    """Run one already-Guarded query and return a compact answer.

    The Guard has already decided this query may run; this function only has to
    run it safely and describe what happened.
    """
    rows_cap = clamp_rows(row_limit)
    seconds = clamp_seconds(time_limit)

    result = QueryResult(row_limit=rows_cap, time_limit=seconds)
    began = time.perf_counter()

    try:
        with connection.cursor() as cursor:
            result.read_only_transaction = _start_read_only(connection, cursor)
            _apply_driver_timeout(connection, cursor, seconds)
            _bound_production(cursor, rows_cap)

            cursor.execute(query)
            result.columns = [column[0] for column in (cursor.description or [])]
            _fetch_into(cursor, rows_cap, result)
    except Exception as exc:  # noqa: BLE001 - the database's own words, passed on
        if _is_timeout(exc):
            result.truncated = True
            result.truncation_reason = TIME_LIMIT
        else:
            result.error = _describe(exc)
    finally:
        try:
            connection.rollback()
        except Exception:  # noqa: BLE001 - a failed rollback must not lose the answer
            pass
        result.elapsed_ms = int((time.perf_counter() - began) * 1000)

    result.row_count = len(result.rows)
    return result


def _start_read_only(connection, cursor) -> bool:
    """Ask for a read-only transaction. Returns whether it is in force.

    Not being able to ask is not fatal — the Guard has already refused anything
    that writes — but it must not pass silently, because the read-only
    transaction is the barrier behind the Guard. The caller reports it.
    """
    try:
        cursor.execute(READ_ONLY_PREAMBLE)
        return True
    except Exception:  # noqa: BLE001 - the account may not be allowed to ask
        return False


def _apply_driver_timeout(connection, cursor, seconds: int) -> None:
    """Set the driver's per-call timeout, in milliseconds.

    ``call_timeout`` belongs to the connection, not the cursor. A stand-in that
    keeps it on the cursor is honoured too, so a fake need not mirror the driver.
    """
    _set_quietly(connection, "call_timeout", seconds * 1000)
    _set_quietly(cursor, "call_timeout", seconds * 1000)


def _bound_production(cursor, rows_cap: int) -> None:
    """Tell the driver not to pull more than the cap plus one row.

    Oracle 11g has no row-limiting clause, and wrapping the caller's SQL in an
    inline view would break queries whose columns share a name or that end in
    ``ORDER BY``. So the bound is put where the driver already has one: the
    prefetch size and the array size. The driver then stops asking the database
    for more, and closing the cursor cancels whatever is left in the pipeline.
    """
    for attribute in ("prefetchrows", "arraysize"):
        _set_quietly(cursor, attribute, rows_cap + 1)


def _set_quietly(holder, attribute: str, value: int) -> None:
    """Set a driver attribute, tolerating a holder that does not offer it."""
    try:
        setattr(holder, attribute, value)
    except Exception:  # noqa: BLE001 - a stand-in need not implement it
        pass


def _fetch_into(cursor, rows_cap: int, result: QueryResult) -> None:
    """Fill the result's rows, keeping what arrived when the time limit fires.

    Fetched in modest batches rather than one huge array, so a query stopped
    part way through still returns the rows it managed to produce. One row past
    the cap is requested; its arrival is how truncation is noticed.
    """
    rows: list[list[Any]] = []
    try:
        while len(rows) <= rows_cap:
            want = min(rows_cap + 1 - len(rows), FETCH_BATCH)
            batch = cursor.fetchmany(want)
            if not batch:
                break
            rows.extend([value_for_row(value) for value in record] for record in batch)
    except Exception as exc:  # noqa: BLE001 - a timeout keeps the rows we have
        if not _is_timeout(exc):
            raise
        # A time-limited query still returns what it managed to fetch.
        result.truncated = True
        result.truncation_reason = TIME_LIMIT

    if len(rows) > rows_cap:
        result.truncated = True
        if result.truncation_reason == NO_TRUNCATION:
            result.truncation_reason = ROW_LIMIT
    result.rows = rows[:rows_cap]


#: Markers the driver and the database use when a call is stopped by time rather
#: than refused on its merits. Reported as a time-limit truncation, not an error.
_TIMEOUT_MARKERS = ("dpy-4011", "timed out", "ora-01013", "ora-12170")


def _is_timeout(exc: Exception) -> bool:
    """Whether this is the driver stopping the query, not the database refusing it."""
    names = " ".join(base.__name__ for base in type(exc).__mro__).lower()
    if "timeout" in names:
        return True
    message = str(exc).lower()
    return any(marker in message for marker in _TIMEOUT_MARKERS)


def _describe(exc: Exception) -> OracleError:
    """The database's own words: its code and message, and nothing else.

    Connection details and credentials never appear in a driver message, and no
    part of the connection is added here.
    """
    message = getattr(exc, "message", None)
    if not isinstance(message, str):
        first = getattr(exc, "args", (None,))[0]
        message = getattr(first, "message", None)
        if not isinstance(message, str):
            message = str(exc)
    return OracleError(code=error_code_of(exc), message=message)
