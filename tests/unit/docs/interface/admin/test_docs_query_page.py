"""/admin/docs/query: where Ask sits (#448) and what a click starts (#480)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import background_tasks, ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.events import ClickEventArguments, handle_event  # noqa: E402
from nicegui.page import page as Page  # noqa: E402

from src.docs.interface.admin.pages import docs_page  # noqa: E402


async def _open(monkeypatch) -> Client:
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(docs_page, "require_auth", session)
    monkeypatch.setattr(docs_page, "admin_layout", lambda *a, **k: None)
    with Client(Page("/_docs_query_test")) as client:
        await docs_page.docs_query_page()
    return client


async def test_ask_comes_before_the_answer(monkeypatch):
    client = await _open(monkeypatch)

    elements = list(client.elements.values())
    ask = next(e for e in elements if isinstance(e, ui.button) and e.text == "Ask")
    answer = next(e for e in elements if isinstance(e, ui.card))
    top_k = next(e for e in elements if isinstance(e, ui.number))
    assert ask.parent_slot is not None
    order = list(ask.parent_slot.children)

    assert order.index(top_k) < order.index(ask) < order.index(answer)


class _SlowService:
    """Holds every question until released; optionally fails the first one."""

    def __init__(self, *, fail_first: bool = False) -> None:
        self.asked: list[str] = []
        self.release = asyncio.Event()
        self._fail_first = fail_first

    async def answer_question(self, *, question: str, top_k: int):
        self.asked.append(question)
        await self.release.wait()
        if self._fail_first and len(self.asked) == 1:
            raise RuntimeError("query backend down")
        return SimpleNamespace(answer="done", citations=[]), 0


async def _open_with(monkeypatch, service: _SlowService):
    """The page over ``service``: its Ask button, the tasks clicks start, a click."""
    monkeypatch.setattr(
        docs_page.docs_admin_page, "_get_extra_service", lambda _name: service
    )
    client = await _open(monkeypatch)
    elements = list(client.elements.values())
    ask = next(e for e in elements if isinstance(e, ui.button) and e.text == "Ask")
    next(e for e in elements if isinstance(e, ui.textarea)).set_value("why?")

    running: list[asyncio.Task] = []
    monkeypatch.setattr(
        background_tasks,
        "create_or_defer",
        lambda task, **_: running.append(asyncio.create_task(task)),
    )

    async def click() -> None:
        """Send the click without waiting for what it starts."""
        slot = ask.parent_slot
        assert slot is not None
        with slot:
            for listener in ask._event_listeners.values():  # noqa: SLF001
                handle_event(
                    listener.handler,
                    ClickEventArguments(sender=ask, client=client),
                )
        await asyncio.sleep(0)

    return ask, running, click


@pytest.mark.parametrize("fail_first", [False, True])
async def test_one_question_at_a_time(monkeypatch, fail_first):
    service = _SlowService(fail_first=fail_first)
    ask, running, click = await _open_with(monkeypatch, service)

    await click()
    # A click sent before the browser learned that the button is disabled.
    await click()

    assert service.asked == ["why?"]
    assert "loading" in ask.props, "the ignored click must not free the button"

    service.release.set()
    await asyncio.gather(*running)
    assert "loading" not in ask.props

    # Answered or failed, the next question goes through.
    await click()
    await asyncio.gather(*running)
    assert service.asked == ["why?", "why?"]


async def test_a_cancelled_question_frees_the_page(monkeypatch):
    # Nothing in the page catches a cancellation, so only its cleanup frees it.
    service = _SlowService()
    ask, running, click = await _open_with(monkeypatch, service)

    await click()
    running[0].cancel()
    await asyncio.gather(*running, return_exceptions=True)
    assert "loading" not in ask.props

    service.release.set()
    await click()
    await asyncio.gather(*running[1:])
    assert service.asked == ["why?", "why?"]
