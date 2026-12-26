"""/admin/docs/query: Ask sits under the inputs, above the answer (#448)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.page import page as Page  # noqa: E402

from src.docs.interface.admin.pages import docs_page  # noqa: E402


async def test_ask_comes_before_the_answer(monkeypatch):
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(docs_page, "require_auth", session)
    monkeypatch.setattr(docs_page, "admin_layout", lambda *a, **k: None)
    with Client(Page("/_docs_query_test")) as client:
        await docs_page.docs_query_page()

    elements = list(client.elements.values())
    ask = next(e for e in elements if isinstance(e, ui.button) and e.text == "Ask")
    answer = next(e for e in elements if isinstance(e, ui.card))
    top_k = next(e for e in elements if isinstance(e, ui.number))
    assert ask.parent_slot is not None
    order = list(ask.parent_slot.children)

    assert order.index(top_k) < order.index(ask) < order.index(answer)
