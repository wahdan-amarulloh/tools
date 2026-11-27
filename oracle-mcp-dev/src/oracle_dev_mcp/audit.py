"""The Audit Log: an append-only record of what Claude did, never what it saw.

One JSON record per line, kept under the user's local application data so it is
outside every repository and can never be committed. A record names the time,
the Tool, the SQL or parameters, the row count, the duration and the outcome;
a refused call also carries the Guard's reason.

Result data is deliberately absent. The log is a record of the calls, not a
copy of the Dev Database, so a leaked log leaks no rows.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from mcp.server.mcpserver.exceptions import ToolError

#: Folder under the user's local application data; the log lives inside it.
APPLICATION_FOLDER = "oracle-mcp-dev"
LOG_NAME = "audit.jsonl"


class ToolRefused(Exception):
    """A Tool declined to run, with the reason a caller and the log both need."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def default_path() -> Path:
    """The agreed location: ``%LOCALAPPDATA%\\oracle-mcp-dev\\audit.jsonl``."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / APPLICATION_FOLDER / LOG_NAME


def row_count_of(result: Any) -> int | None:
    """How many rows a Tool returned, read from the payload it gave the caller.

    Knows only the two shapes the Tools use: an explicit ``row_count`` and a
    listing of ``objects`` or ``rows``. Anything else counts as unknown.
    """
    if result is None:
        return None
    count = getattr(result, "row_count", None)
    if isinstance(count, int):
        return count
    for attribute in ("objects", "rows"):
        rows = getattr(result, attribute, None)
        if isinstance(rows, (list, tuple)):
            return len(rows)
    return None


class AuditLog:
    """Appends one record per Tool call. Existing records are never rewritten."""

    def __init__(self, path: Path | None = None, warn: Callable[[str], None] | None = None):
        self.path = Path(path) if path is not None else default_path()
        self._warn = warn if warn is not None else warning_to_stderr
        self._lock = threading.Lock()

    def record(
        self,
        *,
        tool: str,
        parameters: dict[str, Any] | None = None,
        row_count: int | None = None,
        duration_ms: float | None = None,
        outcome: str = "ok",
        refusal_reason: str | None = None,
        error: str | None = None,
        started: datetime | None = None,
    ) -> None:
        """Append one line. A logging fault never fails the Tool call itself."""
        entry = {
            "time": (started or datetime.now(timezone.utc)).isoformat(),
            "tool": tool,
            "parameters": _plain(parameters or {}),
            "row_count": row_count,
            "duration_ms": None if duration_ms is None else round(duration_ms, 3),
            "outcome": outcome,
        }
        if refusal_reason is not None:
            entry["refusal_reason"] = refusal_reason
        if error is not None:
            entry["error"] = error

        line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                    handle.write(line)
                    handle.flush()
        except OSError as exc:  # a lost log line must not lose the answer
            self._warn(
                f"oracle-dev could not append to the Audit Log at {self.path}: {exc}. "
                "The Tool call itself was unaffected."
            )


def audit_tool(audit: AuditLog, name: str, function: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a Tool so that every call — accepted, refused or failed — is recorded.

    The wrapper sits at the Tool seam, so the record describes exactly what a
    caller asked for and exactly what came back, and nothing below it has to
    know the log exists.
    """

    @wraps(function)
    def audited(*args, **kwargs):
        started = datetime.now(timezone.utc)
        began = time.perf_counter()
        parameters = _parameters_of(function, args, kwargs)
        try:
            result = function(*args, **kwargs)
        except ToolRefused as refusal:
            audit.record(
                tool=name,
                parameters=parameters,
                duration_ms=_elapsed(began),
                outcome="refused",
                refusal_reason=refusal.reason,
                started=started,
            )
            raise
        except Exception as exc:
            audit.record(
                tool=name,
                parameters=parameters,
                duration_ms=_elapsed(began),
                outcome="error",
                error=str(exc),
                started=started,
            )
            raise

        audit.record(
            tool=name,
            parameters=parameters,
            row_count=row_count_of(result),
            duration_ms=_elapsed(began),
            outcome="ok",
            started=started,
        )
        return result

    return audited


def explained_tool(
    audit: AuditLog,
    name: str,
    function: Callable[..., Any],
    reason_class: type[Exception],
) -> Callable[..., Any]:
    """Wrap a Tool so an exception's ``reason`` reaches the caller verbatim.

    The SDK replaces any other exception with "Error executing tool <name>", which
    would drop the reason and leave Claude retrying blindly. The Audit Log wrapper
    sits underneath, so the record is written before the reason is translated: the
    Tool raises, the log sees it, and only then does the caller see why.
    """

    audited = audit_tool(audit, name, function)

    @wraps(function)
    def translated(*args, **kwargs):
        try:
            return audited(*args, **kwargs)
        except reason_class as explained:
            raise ToolError(explained.reason) from explained

    return translated


def _elapsed(began: float) -> float:
    return (time.perf_counter() - began) * 1000.0


def _parameters_of(function: Callable[..., Any], args: tuple, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the caller's arguments by name, so the log reads like the call.

    Values equal to a parameter's default are left out: the dispatcher fills
    defaults in before the Tool sees them, and a record that repeats every
    default is noise around the one argument that mattered.
    """
    try:
        signature = inspect.signature(function)
        bound = signature.bind_partial(*args, **kwargs)
    except (TypeError, ValueError):
        return {"args": list(args), **kwargs}

    supplied: dict[str, Any] = {}
    for name, value in bound.arguments.items():
        parameter = signature.parameters.get(name)
        if parameter is not None and parameter.default is not inspect.Parameter.empty:
            if value == parameter.default:
                continue
        supplied[name] = value
    return supplied


def _plain(value: Any) -> Any:
    """Make values JSON-safe without consulting them for content."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def warning_to_stderr(message: str) -> None:
    """The server's default way of saying something at startup."""
    print(message, file=sys.stderr, flush=True)
