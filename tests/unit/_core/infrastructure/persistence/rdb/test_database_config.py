"""The connection options of stg and prod must be ones the async driver takes.

An unknown option is a ``TypeError`` on every connection attempt, before the
network is reached. Both drivers name their options in the signature of
``connect``, so this needs no database server.
"""

import inspect

import aiomysql
import asyncpg
import pytest

from src._core.infrastructure.persistence.rdb import bounded_connection
from src._core.infrastructure.persistence.rdb.config import DatabaseConfig

CONNECT = {"postgresql": asyncpg.connect, "mysql": aiomysql.connect}

# In seconds. No connection shows that one of these is missing.
LIMITS = {
    "postgresql": {"timeout": 10, "command_timeout": 35},
    "mysql": {"connect_timeout": 10},
}


@pytest.mark.parametrize("env", ["stg", "prod"])
@pytest.mark.parametrize("engine", CONNECT)
def test_the_async_driver_accepts_every_connect_option(env: str, engine: str):
    options = DatabaseConfig.from_env(env, engine).connect_args

    assert LIMITS[engine].items() <= options.items()
    accepted = inspect.signature(CONNECT[engine]).parameters
    assert set(options) - set(accepted) == set()


@pytest.mark.parametrize("env", ["quickstart", "local", "dev"])
@pytest.mark.parametrize("engine", [*CONNECT, "sqlite"])
def test_other_environments_set_no_connect_option(env: str, engine: str):
    config = DatabaseConfig.from_env(env, engine)

    assert config.connect_args == {}
    assert config.bounded_waits is False


@pytest.mark.parametrize("env", ["stg", "prod"])
def test_the_waits_are_bounded(env: str):
    assert DatabaseConfig.from_env(env, "postgresql").bounded_waits is True
    assert DatabaseConfig.from_env(env, "mysql").bounded_waits is True
    assert DatabaseConfig.from_env(env, "sqlite").bounded_waits is False


def test_the_engine_may_be_written_with_capitals():
    for written, engine in (("PostgreSQL", "postgresql"), ("MySQL", "mysql")):
        assert DatabaseConfig.from_env("prod", written) == DatabaseConfig.from_env(
            "prod", engine
        )


def test_the_session_names_its_process():
    postgresql = DatabaseConfig.from_env("prod", application_name="worker")
    mysql = DatabaseConfig.from_env("prod", "mysql", application_name="worker")
    default = DatabaseConfig.from_env("prod")

    def name(config: DatabaseConfig) -> str:
        return config.connect_args["server_settings"]["application_name"]

    assert name(postgresql) == "worker"
    assert mysql.connect_args["program_name"] == "worker"
    # Also shows that the first call left the shared settings alone.
    assert name(default) == "server_api"


def test_the_client_waits_longer_than_the_server_works():
    """Otherwise a slow query costs its connection instead of ending with an error."""
    options = DatabaseConfig.from_env("prod", "postgresql").connect_args
    server_limit = int(options["server_settings"]["statement_timeout"]) / 1000

    assert server_limit < options["command_timeout"]
    assert server_limit < bounded_connection.ANSWER_LIMIT
    assert (
        bounded_connection.CONNECT_LIMIT,
        bounded_connection.PING_LIMIT,
        bounded_connection.CLOSE_LIMIT,
        bounded_connection.ANSWER_LIMIT,
    ) == (10, 5, 2, 35)
