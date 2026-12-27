"""The database server that ``TEST_DB_*`` points the tests at."""

import os
from typing import Any

from src._core.infrastructure.persistence.rdb.database import create_sync_dsn

ENGINE = os.environ.get("TEST_DB_ENGINE", "sqlite").lower()

# What the official images use when only a password is set.
_DEFAULTS = {
    "postgresql": {"user": "postgres", "port": "5432", "name": "postgres"},
    "mysql": {"user": "root", "port": "3306", "name": "mysql"},
}

if ENGINE not in ("sqlite", *_DEFAULTS):
    raise ValueError(f"Unknown TEST_DB_ENGINE {ENGINE!r}")


def server_options(engine: str = ENGINE) -> dict[str, Any]:
    """``Database`` arguments for the server under test. Not for SQLite."""
    defaults = _DEFAULTS[engine]
    return {
        "database_engine": engine,
        "database_user": os.environ.get("TEST_DB_USER", defaults["user"]),
        "database_password": os.environ.get("TEST_DB_PASSWORD", "postgres"),
        "database_host": os.environ.get("TEST_DB_HOST", "localhost"),
        "database_port": int(os.environ.get("TEST_DB_PORT", defaults["port"])),
        "database_name": os.environ.get("TEST_DB_NAME", defaults["name"]),
    }


def sync_dsn(options: dict[str, Any]) -> str:
    """The URL for ``create_engine`` from the same options."""
    options = dict(options)
    return create_sync_dsn(engine=options.pop("database_engine"), **options)
