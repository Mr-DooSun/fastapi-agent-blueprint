from copy import deepcopy
from typing import Any

from pydantic import BaseModel, Field

from src._core.database_ssl import resolve_ssl_mode

# ---------------------------------------------------------------------------
# Environment profiles: base pool/connection settings per environment
# ---------------------------------------------------------------------------
_ENV_PROFILES: dict[str, dict[str, Any]] = {
    "local": {"echo": True, "pool_size": 5, "max_overflow": 10},
    "dev": {"echo": True, "pool_size": 5, "max_overflow": 10},
    "stg": {"echo": False, "pool_size": 10, "max_overflow": 20},
    "prod": {"echo": False, "pool_size": 10, "max_overflow": 20},
}

# ---------------------------------------------------------------------------
# Engine-specific connect_args for production-like environments (stg, prod).
# Only the async engine gets them, so they must be names asyncpg and aiomysql
# accept: an unknown one fails every connection.
#
# The server ends a statement after 30 seconds. The client waits a little longer:
# its own limit is for a server that does not answer, and it costs the connection.
# ---------------------------------------------------------------------------
_PG_STRICT_CONNECT_ARGS: dict[str, Any] = {
    "timeout": 10,
    "command_timeout": 35,
    "server_settings": {
        "statement_timeout": "30000",
        "idle_in_transaction_session_timeout": "300000",
    },
}

# aiomysql has no read or write timeout; ``bounded_connection`` adds the limit.
# ``max_execution_time`` covers only SELECT. MariaDB does not know it and skips a
# comment with this version number.
_MYSQL_STRICT_CONNECT_ARGS: dict[str, Any] = {
    "connect_timeout": 10,
    "init_command": (
        "SET SESSION innodb_lock_wait_timeout = 30, SESSION lock_wait_timeout = 30"
        " /*!50708 , SESSION max_execution_time = 30000 */"
    ),
}


def _build_connect_args(engine: str, env: str, application_name: str) -> dict[str, Any]:
    """Build engine-specific connect_args for production-like environments."""
    if env not in ("stg", "prod"):
        return {}
    if engine == "postgresql":
        args = deepcopy(_PG_STRICT_CONNECT_ARGS)
        args["server_settings"]["application_name"] = application_name
        return args
    if engine == "mysql":
        return {**_MYSQL_STRICT_CONNECT_ARGS, "program_name": application_name}
    return {}


class DatabaseConfig(BaseModel):
    echo: bool = False
    pool_size: int = 5
    max_overflow: int = 10
    pool_recycle: int = 3600
    pool_pre_ping: bool = True
    connect_args: dict[str, Any] = Field(default_factory=dict)
    # Limit every wait for the server, see ``bounded_connection``.
    bounded_waits: bool = False
    # As ``resolve_ssl_mode`` returns it.
    ssl_mode: str | None = None
    ssl_ca: str | None = None

    @classmethod
    def from_env(
        cls,
        env: str,
        engine: str = "postgresql",
        *,
        pool_size: int | None = None,
        max_overflow: int | None = None,
        pool_recycle: int | None = None,
        echo: bool | None = None,
        application_name: str = "server_api",
        ssl_mode: str | None = None,
        ssl_ca: str | None = None,
    ) -> "DatabaseConfig":
        """Create configuration based on environment and engine.

        Environment profiles provide sensible defaults.
        Explicit keyword arguments override profile values.
        ``application_name`` tells the database which process a session is from:
        ``pg_stat_activity`` on PostgreSQL, ``session_connect_attrs`` on MySQL.
        """
        engine = engine.lower()
        profile = _ENV_PROFILES.get(env, _ENV_PROFILES["local"])
        connect_args = _build_connect_args(engine, env, application_name)

        config = {
            "pool_recycle": 3600,
            "pool_pre_ping": True,
            **profile,
            "connect_args": connect_args,
            "bounded_waits": bool(connect_args),
            "ssl_mode": resolve_ssl_mode(engine, env, ssl_mode, ssl_ca),
            "ssl_ca": ssl_ca,
        }

        # Apply explicit overrides (from DATABASE_* env vars via Settings)
        if pool_size is not None:
            config["pool_size"] = pool_size
        if max_overflow is not None:
            config["max_overflow"] = max_overflow
        if pool_recycle is not None:
            config["pool_recycle"] = pool_recycle
        if echo is not None:
            config["echo"] = echo

        return cls(**config)
