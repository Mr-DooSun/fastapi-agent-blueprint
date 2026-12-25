"""\"Run sample\" on /admin/agents through the wired app (#456).

Bootstrap wiring, the real workflow on the stub model, the ledger and the audit
log. A click carries no HTTP request, so this also shows that the rows of one run
can be found by ``request_id``, which the call tree (#457) relies on.
"""

from __future__ import annotations

import pytest

pytest.importorskip("nicegui")
pytest.importorskip("pydantic_ai")

from nicegui import ui  # noqa: E402

from src._apps.admin.pages import agents  # noqa: E402
from src._core.infrastructure.admin.audit import (  # noqa: E402
    AdminAction,
    AuditResult,
)
from src._core.infrastructure.admin.audit.dtos.audit_log_dto import (  # noqa: E402
    AuditLogFilter,
)
from src._core.infrastructure.admin.audit.logger import (  # noqa: E402
    get_audit_repository,
)
from src.admin_identity.domain.dtos.admin_identity_dto import (  # noqa: E402
    AdminSessionDTO,
)


async def _run_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from nicegui.client import Client
    from nicegui.page import page as Page

    async def signed_in(*, page_key: str) -> AdminSessionDTO:
        return AdminSessionDTO(user_id=1, username="operator", permissions=[page_key])

    async def no_refresh() -> None: ...

    monkeypatch.setattr(agents, "require_auth", signed_in)
    with Client(Page("/_agents_sample_e2e")):
        await agents._run_sample(  # noqa: SLF001
            "research_assistant",
            agents.sample_runs["research_assistant"],
            ui.button(),
            no_refresh,
        )


async def test_rows_of_one_run_share_a_request_id_with_its_audit_entry(monkeypatch):
    from src._apps.server.app import app

    await _run_once(monkeypatch)
    await _run_once(monkeypatch)

    assert agents.runs_provider is not None
    latest, previous = await agents.runs_provider().get_recent_top_level_calls(limit=2)
    assert latest.agent_name == previous.agent_name == "research_assistant"
    assert latest.request_id and previous.request_id
    assert latest.request_id != previous.request_id

    ledger = app.state.container.ai_usage_container.ai_usage_service()
    calls, _ = await ledger.get_usage_logs(page=1, page_size=100)
    tree = [call for call in calls if call.request_id == latest.request_id]
    assert {(call.agent_name, call.parent_call_id) for call in tree} == {
        ("research_assistant", None),
        ("classification", latest.call_id),
        ("docs_answer", latest.call_id),
        ("research_summary", latest.call_id),
    }

    entries, _ = await get_audit_repository().list_filtered(
        AuditLogFilter(actions=(AdminAction.AGENT_SAMPLE_RUN,)), page=1, page_size=2
    )
    # A set: two entries of the same second have no defined order.
    assert {(e.record_id, e.result, e.correlation_id) for e in entries} == {
        ("research_assistant", AuditResult.SUCCESS, latest.request_id),
        ("research_assistant", AuditResult.SUCCESS, previous.request_id),
    }
