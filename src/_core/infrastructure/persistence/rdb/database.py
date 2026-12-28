import logging
import sys
from collections.abc import AsyncGenerator, Awaitable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote_plus

import structlog
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.persistence.rdb.bound_value_redaction import (
    hide_bound_values_in_errors,
)
from src._core.infrastructure.persistence.rdb.bounded_connection import (
    bounded_connect_args,
    replace_silent_connections,
)
from src._core.infrastructure.persistence.rdb.config import DatabaseConfig
from src._core.infrastructure.persistence.rdb.exceptions import DatabaseException
from src._core.infrastructure.persistence.rdb.sqlite_connection import (
    LockReleasingConnection,
)
from src._core.infrastructure.persistence.rdb.tls import (
    async_ssl_args,
    create_sync_engine,
)

_logger = structlog.stdlib.get_logger(__name__)

# ---------------------------------------------------------------------------
# Driver mappings per engine
# ---------------------------------------------------------------------------
ASYNC_DRIVERS: dict[str, str] = {
    "postgresql": "asyncpg",
    "mysql": "aiomysql",
    "sqlite": "aiosqlite",
}

SYNC_DRIVERS: dict[str, str] = {
    "postgresql": "psycopg",
    "mysql": "pymysql",
    "sqlite": "",
}

# Pool kwargs that SQLite does not support
_SQLITE_EXCLUDED_POOL_KEYS = frozenset({"pool_size", "max_overflow", "pool_pre_ping"})


# ---------------------------------------------------------------------------
# DSN builders
# ---------------------------------------------------------------------------
def _build_dsn(
    engine: str,
    driver: str,
    database_user: str,
    database_password: str,
    database_host: str,
    database_port: int,
    database_name: str,
) -> str:
    dialect = f"{engine}+{driver}" if driver else engine
    if engine == "sqlite":
        return f"{dialect}:///{database_name}"
    return (
        f"{dialect}://{database_user}:{database_password}"
        f"@{database_host}:{database_port}/{database_name}"
    )


def create_async_dsn(
    engine: str,
    database_user: str,
    database_password: str,
    database_host: str,
    database_port: int,
    database_name: str,
) -> str:
    return _build_dsn(
        engine=engine,
        driver=ASYNC_DRIVERS[engine],
        database_user=database_user,
        database_password=database_password,
        database_host=database_host,
        database_port=database_port,
        database_name=database_name,
    )


def create_sync_dsn(
    engine: str,
    database_user: str,
    database_password: str,
    database_host: str,
    database_port: int,
    database_name: str,
) -> str:
    return _build_dsn(
        engine=engine,
        driver=SYNC_DRIVERS[engine],
        database_user=database_user,
        database_password=database_password,
        database_host=database_host,
        database_port=database_port,
        database_name=database_name,
    )


# ---------------------------------------------------------------------------
# Engine kwargs helper
# ---------------------------------------------------------------------------
def _engine_kwargs(
    config: DatabaseConfig,
    engine: str,
    *,
    exclude_connect_args: bool = False,
) -> dict[str, Any]:
    """Build SQLAlchemy create_engine kwargs from DatabaseConfig.

    ``echo`` is intentionally stripped from the kwargs — SQLAlchemy's
    ``create_engine(echo=True)`` attaches its own ``StreamHandler`` to
    the ``sqlalchemy.engine`` logger, which double-emits every query
    when the structlog ``ProcessorFormatter`` handler is also installed
    on root. Instead, ``Database.__init__`` translates the flag into
    ``logging.getLogger('sqlalchemy.engine').setLevel(INFO)`` so SQL
    queries flow through the structlog pipeline exactly once.

    With ``echo`` off, SQLAlchemy also leaves the parameters out of its
    error messages. With ``echo`` on they are in the log anyway.

    The async SQLite engine gets its own connection class, because only there can
    a statement be cancelled: see ``LockReleasingConnection``.
    """
    exclude: set[str] = {"echo", "bounded_waits", "ssl_mode", "ssl_ca"}
    if exclude_connect_args:
        exclude.add("connect_args")
    if engine == "sqlite":
        exclude.update(_SQLITE_EXCLUDED_POOL_KEYS)
    kwargs = {
        **config.model_dump(exclude=exclude),
        "hide_parameters": not config.echo,
    }
    if engine == "sqlite" and not exclude_connect_args:
        kwargs["connect_args"] = {
            **config.connect_args,
            "factory": LockReleasingConnection,
        }
    return kwargs


class Base(DeclarativeBase):
    pass


async def _clean_up_after_error(step: Awaitable[None]) -> None:
    """Await a rollback or a close that must not replace the error being handled.

    Both fail on a dead connection, which SQLAlchemy then discards.
    """
    handled = sys.exception()
    try:
        await step
    except Exception as error:
        _logger.warning(
            "database_clean_up_failed",
            error_type=type(error).__name__,
            after_error_type=type(handled).__name__,
        )


class Database:
    def __init__(
        self,
        database_engine: str,
        database_user: str,
        database_password: str,
        database_host: str,
        database_port: int,
        database_name: str,
        config: DatabaseConfig,
    ) -> None:
        engine = database_engine.lower()

        dsn = create_sync_dsn(
            engine=engine,
            database_user=quote_plus(database_user),
            database_password=quote_plus(database_password),
            database_host=database_host,
            database_port=database_port,
            database_name=database_name,
        )

        async_dsn = create_async_dsn(
            engine=engine,
            database_user=quote_plus(database_user),
            database_password=quote_plus(database_password),
            database_host=database_host,
            database_port=database_port,
            database_name=database_name,
        )

        self.engine = create_sync_engine(
            dsn,
            config.ssl_mode,
            config.ssl_ca,
            **_engine_kwargs(config, engine, exclude_connect_args=True),
        )

        async_kwargs = _engine_kwargs(config, engine)
        async_kwargs["connect_args"] |= async_ssl_args(
            engine, config.ssl_mode, config.ssl_ca
        )
        if config.bounded_waits:
            async_kwargs["connect_args"] |= bounded_connect_args(engine)
            async_kwargs["pool_pre_ping"] = False  # replaced below
        self.async_engine = create_async_engine(url=async_dsn, **async_kwargs)
        if config.bounded_waits:
            replace_silent_connections(self.async_engine)

        # ``DatabaseConfig.echo`` used to be passed to ``create_engine``,
        # which in turn installs a ``StreamHandler`` on
        # ``sqlalchemy.engine``. That bypasses the configured structlog
        # pipeline and double-emits every query. Translate the flag into
        # a logger level instead so SQL records flow through the root
        # structlog handler exactly once (#9).
        if config.echo:
            logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)
        else:
            hide_bound_values_in_errors(self.engine)
            hide_bound_values_in_errors(self.async_engine.sync_engine)

        # `async_sessionmaker`, not `sessionmaker(class_=AsyncSession)`: the
        # latter is typed to produce a sync `Session`, so every caller that used
        # the factory directly (rather than through `session()` below) was told
        # its context manager was unusable. The runtime object was already an
        # AsyncSession; only the declared type was wrong.
        self.async_session_factory = async_sessionmaker(
            bind=self.async_engine,
            expire_on_commit=False,
            autoflush=False,
            autocommit=False,
        )

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        # Annotated, not bare `= None`: without it the declared type is `None`,
        # so the `if session:` guards below narrow to `Never` and every
        # `await session.rollback()` reads as un-awaitable to a type checker.
        session: AsyncSession | None = None
        completed = False

        try:
            session = self.async_session_factory()
            yield session
            completed = True
        except BaseCustomException:
            # Domain/infra exceptions raised inside the session block — e.g. a
            # 404 not-found from a repository, or an already-typed
            # ``DatabaseException`` — are meant for the API layer. Roll back any
            # pending writes but let them propagate unchanged instead of masking
            # them as a generic 500 ``DB_INTERNAL_ERROR`` (#245).
            if session:
                await _clean_up_after_error(session.rollback())
            raise
        except IntegrityError:
            if session:
                await _clean_up_after_error(session.rollback())
            raise DatabaseException(
                status_code=400,
                message="Data integrity error",
                error_code="DB_INTEGRITY_ERROR",
            )
        except Exception as e:
            if session:
                await _clean_up_after_error(session.rollback())
            from src._core.config import settings

            raise DatabaseException(
                status_code=500,
                message="Internal database error",
                error_code="DB_INTERNAL_ERROR",
                details={"original_error": str(e)} if settings.is_dev else None,
            )
        finally:
            # Not ``sys.exception()``: the caller may be handling an error of its own.
            if session and completed:
                await session.close()
            elif session:
                await _clean_up_after_error(session.close())

    async def dispose(self) -> None:
        await self.async_engine.dispose()
        self.engine.dispose()

    async def check_connection(self) -> bool:
        try:
            async with self.async_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                return True
        except Exception as e:
            from src._core.config import settings

            raise DatabaseException(
                status_code=503,
                message="Database health check failed",
                error_code="DATABASE_UNHEALTHY",
                details={"original_error": str(e)} if settings.is_dev else None,
            )
