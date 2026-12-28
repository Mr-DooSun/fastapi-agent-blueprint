"""/admin/prompts write path (#451): permission re-check and auditing."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("nicegui")

from src._apps.admin.pages import prompts  # noqa: E402
from src._core.infrastructure.admin import auth as admin_auth  # noqa: E402
from src._core.infrastructure.admin.audit import AdminAction, AuditResult  # noqa: E402
from src.admin_identity.domain.dtos.admin_identity_dto import (  # noqa: E402
    AdminSessionDTO,
)


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def log(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class _Button:
    enabled = True

    def props(self, *args: Any, **kwargs: Any) -> Any:
        return self

    def disable(self) -> None:
        self.enabled = False

    def enable(self) -> None:
        self.enabled = True


async def test_write_refused_after_permission_revoked_is_audited(monkeypatch):
    audit = _Recorder()
    writes: list[str] = []

    async def no_permission(**_: Any) -> None:
        return None

    async def write(user: str) -> None:
        writes.append(user)

    monkeypatch.setattr(admin_auth, "require_auth", no_permission)
    monkeypatch.setattr(admin_auth, "get_audit_logger", lambda: audit)

    async def rerender() -> None:
        raise AssertionError("must not re-render on a refused write")

    await prompts._run_write(  # noqa: SLF001
        AdminSessionDTO(user_id=7, username="operator"),
        action=AdminAction.PROMPT_ACTIVATE,
        name="docs_answer",
        button=_Button(),
        write=write,
        record_id=lambda _: "docs_answer@2",
        success="unused",
        rerender=rerender,
    )

    assert writes == []  # refused before any side effect
    assert audit.calls == [
        {
            "action": AdminAction.PROMPT_ACTIVATE,
            "domain": "prompts",
            "record_id": "docs_answer",
            "result": AuditResult.FAILURE,
            "failure_reason": "PERMISSION_DENIED",
            "admin_user_id": 7,
            "admin_username": "operator",
        }
    ]


async def test_the_button_is_locked_while_the_permission_is_checked(monkeypatch):
    button = _Button()
    enabled_during_check: list[bool] = []

    async def no_permission(**_: Any) -> None:
        enabled_during_check.append(button.enabled)

    monkeypatch.setattr(admin_auth, "require_auth", no_permission)
    monkeypatch.setattr(admin_auth, "get_audit_logger", lambda: _Recorder())

    async def unused(*_args: Any) -> None:
        raise AssertionError("refused before this")

    await prompts._run_write(  # noqa: SLF001
        AdminSessionDTO(user_id=7, username="operator"),
        action=AdminAction.PROMPT_VERSION_SAVE,
        name="docs_answer",
        button=button,
        write=unused,
        record_id=lambda _: "unused",
        success="unused",
        rerender=unused,
    )

    assert enabled_during_check == [False]
    assert button.enabled
