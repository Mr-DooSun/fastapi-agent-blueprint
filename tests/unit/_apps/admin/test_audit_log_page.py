"""/admin/audit-log: the shared pagination and the filter row (#448)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.page import page as Page  # noqa: E402

from src._apps.admin.pages import audit_log  # noqa: E402
from src._core.infrastructure.admin.theme import AdminClasses  # noqa: E402


class _Repository:
    def __init__(self, total: int) -> None:
        self.total = total

    async def list_filtered(self, _filter, *, page: int, page_size: int):
        return [], self.total


async def _open(monkeypatch, total: int) -> list:
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(audit_log, "require_auth", session)
    monkeypatch.setattr(audit_log, "admin_layout", lambda *a, **k: None)
    monkeypatch.setattr(audit_log, "get_audit_repository", lambda: _Repository(total))
    with Client(Page("/_audit_log_test")) as client:
        await audit_log.audit_log_page()
    return list(client.elements.values())


@pytest.mark.parametrize(
    ("total", "label", "disabled"),
    [
        (0, "1 / 1", [True, True]),
        (6, "1 / 1", [True, True]),
        (120, "1 / 3", [True, False]),
    ],
)
async def test_pagination_is_the_shared_one_and_always_there(
    monkeypatch, total, label, disabled
):
    elements = await _open(monkeypatch, total)

    [bar] = [e for e in elements if AdminClasses.PAGINATION in e.classes]
    prev_button, page_label, next_button = list(bar)
    assert [prev_button.text, next_button.text] == ["Previous", "Next"]
    assert page_label.text == label
    assert [b.props.get("disable") is not None for b in (prev_button, next_button)] == (
        disabled
    )
    assert f"Total: {total}" in [e.text for e in elements if isinstance(e, ui.label)]


async def test_since_and_until_wrap_together(monkeypatch):
    elements = await _open(monkeypatch, 0)
    fields = {e.props.get("label"): e for e in elements if isinstance(e, ui.input)}

    group = fields["Since (ISO)"].parent_slot.parent
    assert group is fields["Until (ISO)"].parent_slot.parent
    assert list(group) == [fields["Since (ISO)"], fields["Until (ISO)"]]
