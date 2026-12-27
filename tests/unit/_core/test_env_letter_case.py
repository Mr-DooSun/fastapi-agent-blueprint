"""``ENV`` means the same whatever its letter case.

``Settings`` already accepted ``ENV=PROD``, but some readers compared the raw
value: such a deployment passed the production boot checks and then ran on the
database and HTTP settings of a local machine.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from src._core.environment import normalize_env
from tests.support.container_env import BASE_ENV, REPO_ROOT, resolve_in_env

_PROBE = """
from src._core.config import settings
http = container.http_client()._config
result = {
    "env": settings.env,
    "is_dev": settings.is_dev,
    "log_json": settings.effective_log_json,
    "docs_url": settings.docs_url,
    "database": container.db_config().model_dump(),
    "http_total_timeout": http["timeout"].total,
    "http_connector": http["connector_kwargs"],
}
"""

# What the stricter environments need to boot at all.
_STRICT_ENV = {
    "DATABASE_ENGINE": "postgresql",
    "DATABASE_HOST": "db.internal",
    "DATABASE_NAME": "app",
    "BROKER_TYPE": "rabbitmq",
    "RABBITMQ_URL": "amqp://app:s3cure-value@mq.internal/",
    "JWT_SECRET_KEY": "customer-realm-secret-value-for-this-test",
    "ADMIN_JWT_SECRET_KEY": "admin-realm-secret-value-for-this-test-x",
    "ALLOW_ORIGINS": '["https://app.example.com"]',
}


@cache
def _resolved(env: str) -> dict[str, Any]:
    return resolve_in_env({**_STRICT_ENV, "ENV": env}, _PROBE)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("written", "meant"),
    [("PROD", "prod"), ("Stg", "stg"), ("DEV", "dev"), ("Local", "local")],
)
def test_app_settings_do_not_depend_on_the_letter_case(written: str, meant: str):
    assert _resolved(written) == _resolved(meant)


@pytest.mark.slow
def test_production_settings_differ_from_local_ones():
    """Without this, the comparison above could pass by comparing nothing."""
    prod, local = _resolved("prod"), _resolved("local")

    for key in ("database", "http_total_timeout", "http_connector", "log_json"):
        assert prod[key] != local[key]


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """The files these tests start, in a folder without ``.env`` and ``_env/``.

    In the real one, a developer's ``_env/prod.env`` would send a test to the
    database it names.
    """
    (tmp_path / "scripts").mkdir()
    # Copied: the script looks for ``_env`` next to the file a link points to.
    shutil.copy(REPO_ROOT / "scripts" / "seed_demo_admin.py", tmp_path / "scripts")
    shutil.copy(REPO_ROOT / "alembic.ini", tmp_path)
    (tmp_path / "migrations").symlink_to(REPO_ROOT / "migrations")
    return tmp_path


def _run(
    checkout: Path, *arguments: str, **env: str
) -> subprocess.CompletedProcess[str]:
    passed = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=checkout,
        env={**passed, "PYTHONPATH": str(REPO_ROOT), **BASE_ENV, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.slow
def test_migrations_accept_any_letter_case(checkout: Path):
    done = _run(checkout, "-m", "alembic", "current", ENV="PROD")

    assert done.returncode == 0, done.stderr[-2000:]
    assert "Alembic ENV: prod (source: environment)" in done.stdout


@pytest.mark.parametrize("name", ["production", "Production", "", " prod"])
def test_an_unknown_name_is_left_as_written(name: str):
    assert normalize_env(name) == name


@pytest.mark.slow
@pytest.mark.parametrize("env", ["prod", "PROD", "Stg"])
def test_no_demo_admin_in_a_strict_environment(checkout: Path, env: str):
    script = "scripts/seed_demo_admin.py"
    by_argument = _run(checkout, script, "--env", env)
    # No such file: ENV comes from the process, as it does in a container.
    by_process = _run(
        checkout,
        script,
        "--env",
        "no-such-file",
        **{**_STRICT_ENV, "DATABASE_ENGINE": "sqlite", "DATABASE_NAME": ":memory:"},
        ENV=env,
    )

    for done in (by_argument, by_process):
        assert done.returncode == 2, done.stderr[-2000:]
        assert "Refusing to seed a demo admin" in done.stderr


# ── The demo admin's target ────────────────────────────────────────────────

_ENV_FILE = {
    "ENV": "local",
    "DATABASE_ENGINE": "sqlite",
    "DATABASE_USER": "unused",
    "DATABASE_PASSWORD": "unused",
    "DATABASE_HOST": "unused",
    "DATABASE_PORT": "0",
    "DATABASE_NAME": "./demo.db",
}


def _write(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(f"{name}={value}\n" for name, value in values.items()))


def _seed(checkout: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Without ``BASE_ENV``, which states a target of its own."""
    passed = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    return subprocess.run(
        [sys.executable, "scripts/seed_demo_admin.py", "--env", "demo"],
        cwd=checkout,
        env={
            **passed,
            "PYTHONPATH": str(REPO_ROOT),
            "ADMIN_STORAGE_SECRET": BASE_ENV["ADMIN_STORAGE_SECRET"],
            **env,
        },
        capture_output=True,
        text=True,
        timeout=120,
    )


def _without(name: str) -> dict[str, str]:
    return {key: value for key, value in _ENV_FILE.items() if key != name}


@pytest.mark.slow
@pytest.mark.parametrize(
    ("process", "dotenv", "env_file", "reason"),
    [
        ({"ENV": "PROD"}, {}, _ENV_FILE, "ENV in the process environment names"),
        ({"env": "stg"}, {}, _ENV_FILE, "ENV in the process environment names"),
        ({}, {"ENV": "prod"}, _ENV_FILE, "ENV in .env names"),
        ({}, {}, {**_ENV_FILE, "ENV": "prod"}, "the settings resolve to"),
        ({}, {}, _without("ENV"), "ENV is not set anywhere"),
        ({"ENV": ""}, {}, _without("ENV"), "ENV is not set anywhere"),
        (
            {"DATABASE_HOST": "elsewhere.internal"},
            {},
            _without("DATABASE_HOST"),
            "but not DATABASE_HOST",
        ),
        (
            {},
            {"database_name": "elsewhere.internal"},
            _without("DATABASE_NAME"),
            "but not DATABASE_NAME",
        ),
        (
            {"ENV": "prod", "env": "local"},
            {},
            _ENV_FILE,
            "the process environment sets ENV in more than one letter case",
        ),
        (
            {"DATABASE_NAME": "./demo.db", "database_name": "elsewhere.internal"},
            {},
            _ENV_FILE,
            "the process environment sets DATABASE_NAME in more than one letter case",
        ),
        (
            {},
            {"ENV": "prod", "env": "local"},
            _ENV_FILE,
            ".env sets ENV in more than one letter case",
        ),
        (
            {},
            {},
            {**_ENV_FILE, "database_name": "elsewhere.internal"},
            "the --env file sets DATABASE_NAME in more than one letter case",
        ),
        (
            {"ENV": "local", "env": ""},
            {},
            _without("ENV"),
            "the process environment sets ENV in more than one letter case",
        ),
    ],
)
def test_no_demo_admin_without_a_clearly_stated_target(
    checkout: Path,
    process: dict[str, str],
    dotenv: dict[str, str],
    env_file: dict[str, str],
    reason: str,
):
    strict = _STRICT_ENV if env_file.get("ENV") == "prod" else {}
    _write(checkout / "_env" / "demo.env", {**strict, **env_file})
    _write(checkout / ".env", dotenv)

    done = _seed(checkout, **process)

    assert done.returncode == 2, done.stderr[-2000:]
    assert "Refusing to seed a demo admin: " in done.stderr
    assert reason in done.stderr
    assert "elsewhere.internal" not in done.stdout + done.stderr
    assert not (checkout / "demo.db").exists()


@pytest.mark.slow
@pytest.mark.parametrize("stated_in", ["the --env file", "the process"])
def test_a_clearly_stated_target_gets_the_demo_admin(checkout: Path, stated_in: str):
    process: dict[str, str] = _ENV_FILE
    if stated_in == "the --env file":
        _write(checkout / "_env" / "demo.env", _ENV_FILE)
        # The file states every one of these itself, so they decide nothing.
        process = {"ENV": "dev", "DATABASE_NAME": "elsewhere.db"}
    migrated = _run(checkout, "-m", "alembic", "upgrade", "head", **_ENV_FILE)
    assert migrated.returncode == 0, migrated.stderr[-2000:]

    done = _seed(checkout, **process)

    assert done.returncode == 0, done.stderr[-2000:]
    assert "Demo admin 'demoadmin' created" in done.stdout
    assert not (checkout / "elsewhere.db").exists()
