"""/admin/audit-log: the shared pagination and the filter row (#448)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import background_tasks, ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.events import ClickEventArguments, handle_event  # noqa: E402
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

    slot = fields["Since (ISO)"].parent_slot
    assert slot is not None
    assert list(slot.parent) == [fields["Since (ISO)"], fields["Until (ISO)"]]


class _Recorder:
    """150 rows, three pages; remembers what each load asked for."""

    def __init__(self) -> None:
        self.loads: list[tuple[str | None, int]] = []

    async def list_filtered(self, filter_vo, *, page: int, page_size: int):
        self.loads.append((filter_vo.username_like, page))
        return [], 150


async def test_paging_keeps_the_applied_filter(monkeypatch):
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    repository = _Recorder()
    monkeypatch.setattr(audit_log, "require_auth", session)
    monkeypatch.setattr(audit_log, "admin_layout", lambda *a, **k: None)
    monkeypatch.setattr(audit_log, "get_audit_repository", lambda: repository)
    with Client(Page("/_audit_log_paging_test")) as client:
        await audit_log.audit_log_page()
    username = next(
        e
        for e in client.elements.values()
        if isinstance(e, ui.input) and e.props["label"] == "Username contains"
    )

    async def press(text: str) -> None:
        # Pagination is redrawn after every load, so look the button up each time.
        button = next(
            e
            for e in reversed(list(client.elements.values()))
            if isinstance(e, ui.button) and e.text == text
        )
        pending: list = []
        monkeypatch.setattr(
            background_tasks,
            "create_or_defer",
            lambda task, **_: pending.append(task),
        )
        slot = button.parent_slot
        assert slot is not None
        with slot:
            for listener in button._event_listeners.values():  # noqa: SLF001
                handle_event(
                    listener.handler,
                    ClickEventArguments(sender=button, client=client),
                )
        for task in pending:
            await task

    username.set_value("other")  # typed, not applied
    await press("Next")
    await press("Apply")
    username.set_value("someone else")  # typed over, not applied
    await press("Next")
    await press("Previous")

    assert repository.loads == [
        (None, 1),
        (None, 2),
        ("other", 1),
        ("other", 2),
        ("other", 1),
    ]
