"""Process entry point: configure from the environment, connect, serve over stdio."""

from __future__ import annotations

import sys

from .audit import AuditLog, default_path
from .config import ConfigurationError, Settings
from .connection import StartupError, connect
from .server import build_server


def main() -> int:
    try:
        settings = Settings.from_environment()
        connection = connect(settings)
    except ConfigurationError as exc:
        print(f"oracle-dev cannot start: {exc}", file=sys.stderr, flush=True)
        return 2
    except StartupError as exc:
        print(f"oracle-dev cannot start: {exc}", file=sys.stderr, flush=True)
        return 3

    audit = AuditLog(default_path())
    server = build_server(connect=lambda: connection, audit=audit)
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
