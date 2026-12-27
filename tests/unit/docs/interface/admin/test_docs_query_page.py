"""/admin/docs/query: where Ask sits (#448) and what a click starts (#480)."""

from __future__ import annotations

import asyncio
import gc
import weakref
from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import background_tasks, core, ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.events import ClickEventArguments, handle_event  # noqa: E402
from nicegui.page import page as Page  # noqa: E402

from src._core.infrastructure.admin.theme import AdminClasses  # noqa: E402
from src.docs.interface.admin.pages import docs_page  # noqa: E402

_STARTED: list[asyncio.Task] = []


@pytest.fixture(autouse=True)
async def _no_question_outlives_its_test():
    # A failed assertion can leave a question waiting. Torn down later, it would
    # fail whichever test is running then.
    yield
    for task in _STARTED:
        task.cancel()
    await asyncio.gather(*_STARTED, return_exceptions=True)
    _STARTED.clear()


async def _open(monkeypatch) -> Client:
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(docs_page, "require_auth", session)
    monkeypatch.setattr("src._core.infrastructure.admin.auth.require_auth", session)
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
    """Holds every question until released; fails the calls listed in ``failing``."""

    def __init__(self, *, failing: tuple[int, ...] = ()) -> None:
        self.asked: list[str] = []
        self.release = asyncio.Event()
        self.cancelled: list[str] = []
        self._failing = failing

    async def answer_question(self, *, question: str, top_k: int):
        self.asked.append(question)
        number = len(self.asked)
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.append(question)
            raise
        if number in self._failing:
            raise RuntimeError("query backend down")
        citation = SimpleNamespace(
            source_title=f"source {number}",
            source_id=number,
            excerpt=f"excerpt {number}",
            distance=None,
        )
        return SimpleNamespace(answer=f"answer {number}", citations=[citation]), 1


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
        lambda task, **_: (
            _STARTED.append(asyncio.create_task(task)) or running.append(_STARTED[-1])
        ),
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
        # Once more for the task the handler starts for the question.
        await asyncio.sleep(0)

    return ask, running, click


@pytest.mark.parametrize("fail_first", [False, True])
async def test_one_question_at_a_time(monkeypatch, fail_first):
    service = _SlowService(failing=(1,) if fail_first else ())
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


def _answer_card(ask: ui.button) -> ui.card:
    return next(e for e in ask.client.elements.values() if isinstance(e, ui.card))


def _answer_on_screen(ask: ui.button) -> list[str]:
    """The labels of the answer card; nothing while it is hidden."""
    card = _answer_card(ask)
    if AdminClasses.HIDDEN in card.classes:
        return []
    return [e.text for e in card.descendants() if isinstance(e, ui.label)]


async def test_an_earlier_answer_is_gone_once_the_next_question_starts(monkeypatch):
    service = _SlowService(failing=(2,))
    ask, running, click = await _open_with(monkeypatch, service)

    async def finish() -> None:
        service.release.set()
        await asyncio.gather(*running)
        service.release.clear()

    await click()
    await finish()
    assert {"answer 1", "excerpt 1"} <= set(_answer_on_screen(ask))

    await click()
    assert _answer_on_screen(ask) == [], "while the next question runs"
    assert AdminClasses.HIDDEN in _answer_card(ask).classes
    await finish()
    assert not {"answer 1", "excerpt 1"} & set(_answer_on_screen(ask))

    await click()
    await finish()
    shown = set(_answer_on_screen(ask))
    assert {"answer 3", "excerpt 3"} <= shown
    assert not {"answer 1", "excerpt 1"} & shown


async def test_an_empty_question_leaves_the_answer_on_screen(monkeypatch):
    service = _SlowService()
    service.release.set()
    ask, running, click = await _open_with(monkeypatch, service)
    await click()
    await asyncio.gather(*running)
    before = _answer_on_screen(ask)

    notices: list[str] = []
    monkeypatch.setattr(ui, "notify", lambda message, **_: notices.append(message))
    next(
        e for e in ask.client.elements.values() if isinstance(e, ui.textarea)
    ).set_value("   ")
    await click()
    await asyncio.gather(*running)

    assert notices == ["Question is required"]
    assert service.asked == ["why?"], "nothing was asked"
    assert _answer_on_screen(ask) == before


async def test_ingested_text_may_break_anywhere(monkeypatch):
    service = _SlowService()
    service.release.set()
    ask, running, click = await _open_with(monkeypatch, service)

    await click()
    await asyncio.gather(*running)

    card = next(e for e in ask.client.elements.values() if isinstance(e, ui.card))
    labels = {e.text: e for e in card.descendants() if isinstance(e, ui.label)}
    # An unbroken string in any of these would push the page past the viewport;
    # CI has no browser to measure that.
    for text in ("Question: why?", "answer 1", "[source 1] (source #1)", "excerpt 1"):
        assert "wrap-anywhere" in labels[text].classes, text
    # Line breaks of the question and the answer are kept.
    for text in ("Question: why?", "answer 1"):
        assert AdminClasses.PRE in labels[text].classes, text


def _question_box(ask: ui.button) -> ui.textarea:
    return next(e for e in ask.client.elements.values() if isinstance(e, ui.textarea))


async def test_the_answer_names_the_question_it_answers(monkeypatch):
    service = _SlowService()
    ask, running, click = await _open_with(monkeypatch, service)

    await click()
    _question_box(ask).set_value("typed while waiting")
    service.release.set()
    await asyncio.gather(*running)

    assert _answer_on_screen(ask)[:3] == ["Question: why?", "Answer", "answer 1"]


async def test_a_failure_stays_until_the_next_question(monkeypatch):
    service = _SlowService(failing=(1,))
    service.release.set()
    ask, running, click = await _open_with(monkeypatch, service)
    monkeypatch.setattr(ui, "notify", lambda *_, **__: None)

    await click()
    await asyncio.gather(*running)

    # The safe message, never the exception text.
    assert _answer_on_screen(ask) == [
        "Question: why?",
        "An unexpected error occurred. Please try again later.",
    ]

    _question_box(ask).set_value("again")
    await click()
    await asyncio.gather(*running)
    assert _answer_on_screen(ask)[:2] == ["Question: again", "Answer"]


async def test_a_page_that_is_gone_cancels_its_question(monkeypatch):
    service = _SlowService()
    ask, running, click = await _open_with(monkeypatch, service)
    await click()

    # A dropped connection alone does not delete the page.
    for handler in ask.client.disconnect_handlers:
        ask.client.safe_invoke(handler)
    await asyncio.sleep(0)
    assert service.cancelled == []

    ask.client.delete()
    # A wait with a limit: a question nobody cancels would hang the test.
    await asyncio.wait(running, timeout=1)
    assert service.cancelled == ["why?"]


async def test_a_page_left_during_the_access_check_asks_nothing(monkeypatch):
    service = _SlowService()
    ask, running, click = await _open_with(monkeypatch, service)
    checking, checked = asyncio.Event(), asyncio.Event()

    async def slow_check(**_kwargs):
        checking.set()
        await checked.wait()
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr("src._core.infrastructure.admin.auth.require_auth", slow_check)
    await click()
    await asyncio.wait_for(checking.wait(), timeout=1)

    ask.client.delete()
    checked.set()
    await asyncio.wait(running, timeout=1)

    assert service.asked == []


async def test_a_failure_after_the_page_is_gone_is_still_logged(monkeypatch):
    class _FailsOnTheWayOut(_SlowService):
        async def answer_question(self, *, question: str, top_k: int):
            try:
                return await super().answer_question(question=question, top_k=top_k)
            except asyncio.CancelledError:
                raise RuntimeError("could not close the backend call") from None

    async def ask_then_let_go():
        # Returns no element and keeps no name for the client: a live reference
        # here would let a write to the deleted page succeed.
        ask, running, click = await _open_with(monkeypatch, _FailsOnTheWayOut())
        await click()
        return weakref.ref(ask.client), running

    page, running = await ask_then_let_go()
    logged: list[tuple[str, str]] = []
    monkeypatch.setattr(
        docs_page.AdminErrorHandler,
        "log_error",
        lambda exc, context="": logged.append((context, str(exc))),
    )
    # The notice cannot be shown either; NiceGUI takes that error.
    monkeypatch.setattr(core.app, "handle_exception", lambda _exc: None)

    client = page()
    assert client is not None
    client.delete()
    del client
    gc.collect()
    assert page() is None, "the page's client is gone, as after a real reload"
    await asyncio.wait(running, timeout=1)

    assert ("docs_query", "could not close the backend call") in logged
