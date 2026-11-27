"""Configuration entirely from environment variables.

Nothing secret is read from a file. One database per server instance, so there
is never a question of which database a running process is looking at.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigurationError(Exception):
    """Startup cannot proceed, with a plain-language reason naming the problem."""


@dataclass(frozen=True)
class Settings:
    """Everything the server needs to reach the Dev Database."""

    user: str
    password: str
    dsn: str
    client_library: str

    @classmethod
    def from_environment(cls, environ: dict[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        missing = [
            name
            for name in ("ORACLE_DEV_USER", "ORACLE_DEV_PASSWORD", "ORACLE_DEV_DSN", "ORACLE_DEV_CLIENT_LIB")
            if not (env.get(name) or "").strip()
        ]
        if missing:
            raise ConfigurationError(
                "Missing environment variable(s): "
                + ", ".join(missing)
                + ". Set the Dev Account name, password, connect descriptor and the "
                "location of the 19c client library, then start the server again."
            )
        return cls(
            user=env["ORACLE_DEV_USER"].strip(),
            password=env["ORACLE_DEV_PASSWORD"],
            dsn=env["ORACLE_DEV_DSN"].strip(),
            client_library=env["ORACLE_DEV_CLIENT_LIB"].strip(),
        )
