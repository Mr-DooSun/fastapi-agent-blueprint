"""/admin/audit-log: pagination and filter row (#448), what a load changes (#480)."""

from __future__ import annotations

import asyncio
import inspect
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import background_tasks, ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.events import (  # noqa: E402
    ClickEventArguments,
    GenericEventArguments,
    handle_event,
)
from nicegui.page import page as Page  # noqa: E402

from src._apps.admin.pages import audit_log  # noqa: E402
from src._core.infrastructure.admin.audit import (  # noqa: E402
    AuditLogRecordDTO,
    AuditLogSummaryDTO,
)
from src._core.infrastructure.admin.theme import AdminClasses  # noqa: E402


async def _connected(*_args, **_kwargs) -> None:
    """These clients have no socket, so ``client.connected()`` would never end."""


class _Repository:
    def __init__(self, total: int) -> None:
        self.total = total

    async def list_filtered(self, _filter, *, page: int, page_size: int):
        return [], self.total


async def _open(monkeypatch, total: int) -> list:
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(audit_log, "require_auth", session)
    monkeypatch.setattr("src._core.infrastructure.admin.auth.require_auth", session)
    monkeypatch.setattr(audit_log, "admin_layout", lambda *a, **k: None)
    monkeypatch.setattr(audit_log, "get_audit_repository", lambda: _Repository(total))
    monkeypatch.setattr(Client, "connected", _connected)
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


@pytest.mark.parametrize("label", ["Since (ISO)", "Until (ISO)"])
async def test_a_date_field_is_wide_enough_for_a_timestamp(monkeypatch, label):
    elements = await _open(monkeypatch, 0)
    [field] = [e for e in elements if e.props.get("label") == label]

    # 20rem holds 2026-12-31T23:59:59.999999+09:00. The cap is on the viewport
    # because both rows around the field size to their content, so a percentage of
    # them caps nothing. CI has no browser to measure either.
    assert {"w-80", "max-w-[calc(100vw-2rem)]"} <= set(field.classes)


class _Recorder:
    """150 rows, three pages; remembers each load and can hold or fail it.

    The one row it returns says which filter and page it answers.
    """

    def __init__(self) -> None:
        self.total = 150
        self.loads: list[tuple[str | None, int]] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.fail = False

    async def list_filtered(self, filter_vo, *, page: int, page_size: int):
        self.loads.append((filter_vo.username_like, page))
        await self.gate.wait()
        if self.fail:
            raise RuntimeError("audit store down")
        row = AuditLogSummaryDTO(
            id=1,
            admin_username="ops",
            action="LOGIN",
            domain="auth",
            record_id=f"{filter_vo.username_like}:{page}",
            result="SUCCESS",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        return [row], self.total


class _Screen:
    """The open page: clicks its buttons and reads what it shows."""

    def __init__(self, client: Client, running: list) -> None:
        self.client = client
        self.running: list = running

    def _all(self, kind) -> list:
        return [e for e in self.client.elements.values() if isinstance(e, kind)]

    def button(self, text: str) -> ui.button:
        # Pagination is redrawn after every load, so look the button up each time.
        return next(e for e in reversed(self._all(ui.button)) if e.text == text)

    def type_username(self, value: str) -> None:
        next(
            e for e in self._all(ui.input) if e.props["label"] == "Username contains"
        ).set_value(value)

    async def click(self, text: str) -> None:
        """Send the click without waiting for what it starts."""
        button = self.button(text)
        slot = button.parent_slot
        assert slot is not None
        with slot:
            for listener in button._event_listeners.values():  # noqa: SLF001
                handle_event(
                    listener.handler,
                    ClickEventArguments(sender=button, client=self.client),
                )
        await asyncio.sleep(0)

    async def settle(self) -> None:
        await asyncio.gather(*self.running)

    async def press(self, text: str) -> None:
        await self.click(text)
        await self.settle()

    def shown(self) -> tuple[list[str], list[str]]:
        """``([total, pager label], record column of the table)``."""
        labels = [
            e.text
            for e in self._all(ui.label)
            if e.text.startswith("Total:") or " / " in e.text
        ]
        rows = [
            row["record_id"]
            for grid in self._all(ui.aggrid)
            for row in grid.options["rowData"]
        ]
        return labels, rows


def _serve(monkeypatch, repository: _Recorder) -> None:
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(audit_log, "require_auth", session)
    monkeypatch.setattr("src._core.infrastructure.admin.auth.require_auth", session)
    monkeypatch.setattr(audit_log, "admin_layout", lambda *a, **k: None)
    monkeypatch.setattr(audit_log, "get_audit_repository", lambda: repository)
    monkeypatch.setattr(Client, "connected", _connected)


async def _open_screen(monkeypatch, repository: _Recorder) -> tuple[_Screen, list]:
    """Returns the screen and the list that collects its notifications."""
    _serve(monkeypatch, repository)
    notices: list = []
    monkeypatch.setattr(ui, "notify", lambda message, **_: notices.append(message))
    with Client(Page("/_audit_log_screen_test")) as client:
        await audit_log.audit_log_page()
    running: list = []
    monkeypatch.setattr(
        background_tasks,
        "create_or_defer",
        lambda task, **_: running.append(asyncio.create_task(task)),
    )
    return _Screen(client, running), notices


async def test_paging_keeps_the_applied_filter(monkeypatch):
    repository = _Recorder()
    screen, _ = await _open_screen(monkeypatch, repository)

    screen.type_username("other")  # typed, not applied
    await screen.press("Next")
    await screen.press("Apply")
    screen.type_username("someone else")  # typed over, not applied
    await screen.press("Next")
    await screen.press("Previous")

    assert repository.loads == [
        (None, 1),
        (None, 2),
        ("other", 1),
        ("other", 2),
        ("other", 1),
    ]


async def test_clicks_during_a_slow_load_start_nothing(monkeypatch):
    repository = _Recorder()
    screen, _ = await _open_screen(monkeypatch, repository)
    await screen.press("Next")  # page 2 of 3: both pager buttons are enabled
    before = screen.shown()

    repository.gate.clear()
    await screen.click("Next")
    for text in ("Previous", "Next", "Apply"):
        assert screen.button(text).props.get("disable"), text
    # Clicks sent before the browser learned that the buttons are disabled.
    screen.type_username("other")
    for text in ("Next", "Previous", "Apply"):
        await screen.click(text)

    assert repository.loads == [(None, 1), (None, 2), (None, 3)]
    assert screen.shown() == before, "nothing changes until the load answers"

    repository.gate.set()
    await screen.settle()

    assert screen.shown() == (["Total: 150", "3 / 3"], ["None:3"])
    assert not screen.button("Previous").props.get("disable")
    assert not screen.button("Apply").props.get("disable")


@pytest.mark.parametrize("failing", ["Next", "Previous", "Apply"])
async def test_a_failed_load_changes_nothing_and_says_so(monkeypatch, failing):
    repository = _Recorder()
    screen, notices = await _open_screen(monkeypatch, repository)
    await screen.press("Next")
    before = screen.shown()
    assert before == (["Total: 150", "2 / 3"], ["None:2"])

    screen.type_username("other")
    repository.fail = True
    await screen.press(failing)

    assert screen.shown() == before
    assert len(notices) == 1
    for text in ("Previous", "Next", "Apply"):
        assert not screen.button(text).props.get("disable"), text

    # The next move starts from what is on screen, with the filter that drew it.
    repository.fail = False
    repository.loads.clear()
    await screen.press("Next")

    assert repository.loads == [(None, 3)]
    assert screen.shown() == (["Total: 150", "3 / 3"], ["None:3"])


async def test_the_page_stays_usable_when_the_first_load_fails(monkeypatch):
    repository = _Recorder()
    repository.fail = True
    screen, notices = await _open_screen(monkeypatch, repository)

    assert len(notices) == 1
    assert screen.shown() == (["1 / 1"], [])

    repository.fail = False
    await screen.press("Apply")

    assert screen.shown() == (["Total: 150", "1 / 3"], ["None:1"])


async def test_a_cancelled_load_draws_nothing_and_frees_the_page(monkeypatch):
    repository = _Recorder()
    screen, _ = await _open_screen(monkeypatch, repository)

    repository.gate.clear()
    await screen.click("Next")
    drawn = set(screen.client.elements)
    cancelled = screen.running.pop()
    cancelled.cancel()
    await asyncio.gather(cancelled, return_exceptions=True)

    assert set(screen.client.elements) == drawn

    repository.gate.set()
    repository.loads.clear()
    await screen.press("Apply")

    assert repository.loads == [(None, 1)]
    assert screen.shown() == (["Total: 150", "1 / 3"], ["None:1"])


async def test_the_page_is_sent_before_the_first_load(monkeypatch):
    # A page not built within NiceGUI's response timeout is cancelled and
    # reloaded, so nothing slow may run before the browser has the page.
    repository = _Recorder()
    _serve(monkeypatch, repository)
    browser_connects = asyncio.Event()

    async def connected(*_args, **_kwargs) -> None:
        await browser_connects.wait()

    monkeypatch.setattr(Client, "connected", connected)
    client = Client(Page("/_audit_log_first_load_test"))

    async def open_page() -> None:
        with client:
            await audit_log.audit_log_page()

    opening = asyncio.create_task(open_page())
    for _ in range(20):
        await asyncio.sleep(0)
    assert repository.loads == []
    assert "Loading audit log..." in _texts(client)

    browser_connects.set()
    await opening

    assert repository.loads == [(None, 1)]
    assert "Loading audit log..." not in _texts(client)


async def test_a_row_sends_only_what_the_table_uses(monkeypatch):
    screen, _ = await _open_screen(monkeypatch, _Recorder())

    [grid] = [e for e in screen.client.elements.values() if isinstance(e, ui.aggrid)]
    [row] = grid.options["rowData"]
    columns = {column["field"] for column in grid.options["columnDefs"]}

    # Not admin_user_id or correlation_id: no column shows them. ``id`` opens the
    # detail, which reads the record again on the server.
    assert set(row) == columns | {"id"}


def _texts(client: Client) -> list[str]:
    """The text of every label that is visible."""
    return [
        e.text
        for e in client.elements.values()
        if isinstance(e, ui.label) and e.visible
    ]


def _field(screen: _Screen, label: str) -> ui.input:
    return next(
        e
        for e in screen.client.elements.values()
        if isinstance(e, ui.input) and e.props["label"] == label
    )


async def test_a_failure_stays_on_the_page_until_a_load_succeeds(monkeypatch):
    repository = _Recorder()
    repository.fail = True
    screen, _ = await _open_screen(monkeypatch, repository)
    assert audit_log._LOAD_FAILED in _texts(screen.client)

    repository.fail = False
    await screen.press("Apply")
    assert audit_log._LOAD_FAILED not in _texts(screen.client)

    repository.fail = True
    await screen.press("Next")
    assert audit_log._LOAD_FAILED in _texts(screen.client)
    assert screen.shown() == (["Total: 150", "1 / 3"], ["None:1"])


async def test_the_line_above_the_table_states_the_applied_filter(monkeypatch):
    screen, _ = await _open_screen(monkeypatch, _Recorder())
    assert "Showing: all entries" in _texts(screen.client)

    screen.type_username("ops")
    _field(screen, "Since (ISO)").set_value("2999-01-01T09:00+09:00")
    assert "Showing: all entries" in _texts(screen.client), "typed, not applied"
    await screen.press("Apply")

    applied = 'Showing: username contains "ops"; since 2999-01-01 00:00:00 UTC'
    assert applied in _texts(screen.client)
    screen.type_username("someone else")
    await screen.press("Next")
    assert applied in _texts(screen.client)


@pytest.mark.parametrize("label", ["Since (ISO)", "Until (ISO)"])
@pytest.mark.parametrize("value", ["2999/01/01", "0001-01-01T00:00:00+09:00"])
async def test_an_invalid_date_runs_no_search(monkeypatch, label, value):
    repository = _Recorder()
    screen, _ = await _open_screen(monkeypatch, repository)
    before = screen.shown()
    repository.loads.clear()
    field = _field(screen, label)

    field.set_value(value)
    await screen.press("Apply")

    assert repository.loads == []
    assert screen.shown() == before
    assert field.error == audit_log._INVALID_DATE
    assert field.props["error"] is True

    field.set_value("2999-01-01")
    assert field.error is None
    assert not field.props.get("error")
    await screen.press("Apply")
    assert repository.loads == [(None, 1)]


async def test_a_page_past_the_end_shows_the_last_one(monkeypatch):
    class _Shrinking(_Recorder):
        async def list_filtered(self, filter_vo, *, page: int, page_size: int):
            rows, _ = await super().list_filtered(
                filter_vo, page=page, page_size=page_size
            )
            past_the_end = (page - 1) * page_size >= self.total
            return ([] if past_the_end else rows), self.total

    repository = _Shrinking()
    screen, _ = await _open_screen(monkeypatch, repository)
    await screen.press("Next")

    repository.total = 3
    await screen.press("Next")

    assert screen.shown() == (["Total: 3", "1 / 1"], ["None:1"])


async def test_a_table_that_cannot_be_drawn_leaves_the_pager_usable(monkeypatch):
    repository = _Recorder()
    screen, notices = await _open_screen(monkeypatch, repository)
    await screen.press("Next")

    def broken(*_args) -> None:
        raise RuntimeError("cannot draw")

    monkeypatch.setattr(audit_log, "_render_grid", broken)
    await screen.press("Next")

    assert len(notices) == 1
    assert audit_log._LOAD_FAILED in _texts(screen.client)
    assert screen.shown() == (["2 / 3"], [])
    for text in ("Previous", "Next", "Apply"):
        assert not screen.button(text).props.get("disable"), text


class _Detail(_Recorder):
    def __init__(self) -> None:
        super().__init__()
        self.lookups = 0
        self.lookup = asyncio.Event()

    async def get_by_id(self, audit_id: int):
        self.lookups += 1
        await self.lookup.wait()
        if self.fail:
            raise RuntimeError("audit store down")
        return AuditLogRecordDTO(
            id=audit_id,
            admin_username="ops",
            action="LOGIN",
            domain="auth",
            result="SUCCESS",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )


def _click_row(screen: _Screen) -> None:
    [grid] = [e for e in screen.client.elements.values() if isinstance(e, ui.aggrid)]
    [listener] = [
        item
        for item in grid._event_listeners.values()  # noqa: SLF001
        if item.type == "rowClicked"
    ]
    assert grid.parent_slot is not None
    with grid.parent_slot:
        handle_event(
            listener.handler,
            GenericEventArguments(
                sender=grid, client=screen.client, args={"data": {"id": 1}}
            ),
        )


def _dialogs(screen: _Screen) -> list[ui.dialog]:
    return [e for e in screen.client.elements.values() if isinstance(e, ui.dialog)]


async def test_a_double_click_opens_one_detail(monkeypatch):
    repository = _Detail()
    screen, _ = await _open_screen(monkeypatch, repository)

    _click_row(screen)
    await asyncio.sleep(0)
    _click_row(screen)  # while the first is loading
    repository.lookup.set()
    await screen.settle()
    _click_row(screen)  # while its dialog is open
    await screen.settle()

    assert repository.lookups == 1
    [dialog] = _dialogs(screen)

    dialog.close()
    _click_row(screen)
    await screen.settle()
    assert repository.lookups == 2


async def test_a_failed_detail_lookup_says_so(monkeypatch):
    repository = _Detail()
    repository.lookup.set()
    screen, notices = await _open_screen(monkeypatch, repository)

    repository.fail = True
    _click_row(screen)
    await screen.settle()

    assert len(notices) == 1
    assert _dialogs(screen) == []
    repository.fail = False
    _click_row(screen)
    await screen.settle()
    assert len(_dialogs(screen)) == 1


async def test_a_detail_opened_during_a_load_stays_and_can_be_reopened(monkeypatch):
    repository = _Detail()
    repository.lookup.set()
    screen, _ = await _open_screen(monkeypatch, repository)

    repository.gate.clear()
    await screen.click("Next")
    _click_row(screen)  # on the old table, while the next page loads
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    [dialog] = _dialogs(screen)

    repository.gate.set()
    await screen.settle()

    assert not dialog.is_deleted, "redrawing the table left the open detail"
    assert dialog.value

    dialog.close()
    _click_row(screen)
    await screen.settle()
    assert repository.lookups == 2
    [reopened] = _dialogs(screen)
    assert reopened.value


async def test_entries_that_keep_vanishing_leave_a_page_that_exists(monkeypatch):
    class _Vanishing(_Recorder):
        totals: list[int] = []

        async def list_filtered(self, filter_vo, *, page: int, page_size: int):
            if self.totals:
                self.total = self.totals.pop(0)
            rows, total = await super().list_filtered(
                filter_vo, page=page, page_size=page_size
            )
            return ([] if (page - 1) * page_size >= total else rows), total

    repository = _Vanishing()
    screen, _ = await _open_screen(monkeypatch, repository)
    await screen.press("Next")
    repository.loads.clear()

    repository.totals = [100, 40, 40]  # asked for page 3, then 2, then 1
    await screen.press("Next")

    assert [page for _, page in repository.loads] == [3, 2, 1]
    assert screen.shown() == (["Total: 40", "1 / 1"], ["None:1"])


@pytest.mark.parametrize("fails", [False, True])
async def test_leaving_during_a_slow_first_load_draws_nothing(
    monkeypatch, caplog, fails
):
    repository = _Recorder()
    repository.gate.clear()
    repository.fail = fails
    _serve(monkeypatch, repository)
    logged: list[str] = []
    monkeypatch.setattr(
        audit_log.AdminErrorHandler,
        "log_error",
        lambda _exc, context="": logged.append(context),
    )
    client = Client(Page("/_audit_log_left_test"))

    async def open_page() -> None:
        with client:
            await inspect.unwrap(audit_log.audit_log_page)()

    opening = asyncio.create_task(open_page())
    while not repository.loads:
        await asyncio.sleep(0)
    client.delete()
    repository.gate.set()
    await opening  # raises if the page touches what is gone

    # A real failure of the query is still recorded, and nothing else is.
    assert logged == (["audit_log"] if fails else [])
    assert client.elements == {}
    assert "deleted" not in caplog.text


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("2026-12-31T23:59:59.999999", "2026-12-31 23:59:59.999999"),
        ("2026-12-31T23:59:59", "2026-12-31 23:59:59"),
    ],
)
async def test_the_filter_line_keeps_a_fraction_of_a_second(monkeypatch, value, shown):
    screen, _ = await _open_screen(monkeypatch, _Recorder())
    _field(screen, "Until (ISO)").set_value(value)

    await screen.press("Apply")

    assert f"Showing: before {shown} UTC" in _texts(screen.client)


@pytest.mark.parametrize(
    ("label", "value"),
    [
        ("Username contains", "a" * 256),
        ("Username contains", "ki\x00m"),
        ("Domain (comma-sep)", "auth, \ud800"),
    ],
)
async def test_a_term_that_cannot_be_searched_runs_no_search(monkeypatch, label, value):
    repository = _Recorder()
    screen, _ = await _open_screen(monkeypatch, repository)
    before = screen.shown()
    repository.loads.clear()
    field = _field(screen, label)

    field.set_value(value)
    await screen.press("Apply")

    assert repository.loads == []
    assert screen.shown() == before
    assert field.error is not None and field.error.startswith("Search term ")
    assert field.value == value

    field.set_value("auth")
    assert field.error is None
    await screen.press("Apply")
    assert len(repository.loads) == 1
