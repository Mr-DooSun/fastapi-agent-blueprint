"""Connect to a real server with the settings of stg and prod.

Runs against PostgreSQL and MySQL in their legs of the CI ``test`` matrix. SQLite has no connection options.
"""

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy import text

from src._core.infrastructure.persistence.rdb.config import DatabaseConfig
from src._core.infrastructure.persistence.rdb.database import Database
from tests.db_server import ENGINE, login_options

pytestmark = pytest.mark.skipif(ENGINE == "sqlite", reason="needs a database server")


@pytest_asyncio.fixture(params=["stg", "prod"])
async def database(request) -> AsyncGenerator[Database, None]:
    db = Database(
        **login_options(),
        # The server of the CI ``test`` job for PostgreSQL has no TLS.
        config=DatabaseConfig.from_env(request.param, ENGINE, ssl_mode="disable"),
    )
    yield db
    await db.dispose()


@pytest.mark.asyncio
async def test_the_health_check_passes(database: Database):
    assert await database.check_connection() is True


@pytest.mark.asyncio
@pytest.mark.skipif(ENGINE != "postgresql", reason="PostgreSQL settings")
async def test_the_server_applies_the_session_limits(database: Database):
    async with database.session() as session:
        rows = await session.execute(
            text(
                "SELECT name, setting, source FROM pg_settings WHERE name IN"
                " ('statement_timeout', 'idle_in_transaction_session_timeout',"
                " 'application_name')"
            )
        )

    # Milliseconds. ``client`` is the source of a value this connection asked for.
    assert {tuple(row) for row in rows} == {
        ("statement_timeout", "30000", "client"),
        ("idle_in_transaction_session_timeout", "300000", "client"),
        ("application_name", "server_api", "client"),
    }


@pytest.mark.asyncio
@pytest.mark.skipif(ENGINE != "mysql", reason="MySQL settings")
async def test_mysql_applies_the_session_limits(database: Database):
    async with database.session() as session:
        row = await session.execute(
            text(
                "SELECT @@max_execution_time, @@innodb_lock_wait_timeout,"
                " @@lock_wait_timeout"
            )
        )

    assert tuple(row.one()) == (30000, 30, 30)


@pytest.mark.asyncio
@pytest.mark.skipif(ENGINE != "mysql", reason="MySQL settings")
async def test_mysql_knows_the_process(database: Database):
    async with database.session() as session:
        name = await session.execute(
            text(
                "SELECT attr_value FROM performance_schema.session_connect_attrs"
                " WHERE processlist_id = CONNECTION_ID()"
                " AND attr_name = 'program_name'"
            )
        )

    assert name.scalar_one() == "server_api"
