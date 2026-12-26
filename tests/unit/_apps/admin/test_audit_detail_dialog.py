"""What the audit log page shows for one entry (#448).

An absent state is text: ``(none)`` went through the JSON highlighter, which
marked its characters as invalid tokens (D13). A stored action or result this
version does not know is shown as stored, and marked.
"""

from __future__ import annotations

from datetime import datetime

import pytest

pytest.importorskip("nicegui")

from nicegui import ui  # noqa: E402

from src._apps.admin.pages import audit_log  # noqa: E402
from src._apps.admin.pages.audit_log import _open_detail_dialog  # noqa: E402
from src._core.infrastructure.admin.audit import AdminAction, AuditResult  # noqa: E402
from src._core.infrastructure.admin.audit.dtos.audit_log_dto import (  # noqa: E402
    AuditLogRecordDTO,
    AuditLogSummaryDTO,
)


def _record(**values) -> AuditLogRecordDTO:
    defaults = {
        "id": 1,
        "admin_username": "ops",
        "action": AdminAction.LOGIN,
        "domain": "auth",
        "result": AuditResult.SUCCESS,
        "created_at": datetime(2026, 1, 2, 3, 4, 5),
    }
    return AuditLogRecordDTO(**{**defaults, **values})


def _open(**values) -> list:
    from nicegui.client import Client
    from nicegui.page import page as Page

    with Client(Page("/_audit_dialog_test")) as client:
        _open_detail_dialog(_record(**values))
        return list(client.elements.values())


def _code_blocks(elements) -> list[str]:
    return [e.content for e in elements if isinstance(e, ui.code)]


def _labels(elements) -> list[str]:
    return [e.text for e in elements if isinstance(e, ui.label)]


def test_absent_states_are_plain_labels():
    elements = _open()

    assert _code_blocks(elements) == []
    assert _labels(elements).count("(none)") == 2


def test_a_recorded_state_is_still_highlighted_json():
    elements = _open(after_state={"name": "Kim"})

    assert _code_blocks(elements) == ['{\n  "name": "Kim"\n}']
    assert _labels(elements).count("(none)") == 1


def test_an_unknown_action_and_result_are_shown_as_stored_and_marked():
    labels = _labels(_open(action="UPDATE", result="DENIED"))

    assert any("UPDATE (unknown) · DENIED (unknown)" in text for text in labels)


def test_the_list_marks_only_unknown_values(monkeypatch):
    rows: list = []
    monkeypatch.setattr(
        audit_log.c, "data_grid", lambda columns, data, **_: rows.extend(data)
    )
    values = _record(action="UPDATE").model_dump(
        exclude={"before_state", "after_state"}
    )
    unknown = AuditLogSummaryDTO(**values)
    known = AuditLogSummaryDTO(**{**values, "action": AdminAction.LOGIN})

    audit_log._render_grid([unknown, known], show_detail_cb=None)

    assert [(r["action"], r["result"]) for r in rows] == [
        ("UPDATE (unknown)", "SUCCESS"),
        ("LOGIN", "SUCCESS"),
    ]
