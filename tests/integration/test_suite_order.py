"""Unit tests may run before e2e tests in one process (#518).

``pytest tests/`` runs e2e first, so CI never sees the other order. Each unit
module below once changed the booted server, or kept the process from exiting.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("nicegui")

_ROOT = Path(__file__).resolve().parents[2]
_UNIT_THEN_E2E = (
    "tests/unit/_core/infrastructure/admin/audit/test_audit_phase2.py",
    "tests/unit/_core/infrastructure/admin/audit/test_audit_auth_instrumentation.py",
    "tests/unit/_core/infrastructure/admin/test_auth.py",
    "tests/unit/_apps/worker/test_task_bootstrap_order.py",
    "tests/unit/streaming_chat",
    "tests/unit/tools/test_aws_lambda_deploy.py",
    # What each of them broke, or read.
    "tests/e2e/_core/test_inline_task_runtime.py",
    "tests/e2e/auth/test_auth_router.py::test_register_login_me_refresh_and_logout",
    "tests/e2e/docs/test_docs_router.py"
    "::test_create_large_document_defers_ingestion_to_worker",
    "tests/e2e/research_assistant/test_admin_sample_run.py",
    "tests/e2e/test_admin_behind_proxy.py::test_the_api_keeps_its_addresses",
)


def test_unit_tests_before_e2e_pass_exit_and_leave_the_database_alone(tmp_path):
    configured_database = tmp_path / "developer.db"
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DATABASE_", "TEST_DB_"))
    }
    env |= {
        "ENV": "local",
        "ADMIN_BOOTSTRAP_ENABLED": "false",
        "ADMIN_STORAGE_SECRET": "suite-order-test",
        "DATABASE_ENGINE": "sqlite",
        "DATABASE_NAME": str(configured_database),
        "TEST_DB_ENGINE": "sqlite",
    }

    # A process that does not exit ends in TimeoutExpired.
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + list(_UNIT_THEN_E2E),
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    # SQLite creates the file on the first connection.
    assert not configured_database.exists()
