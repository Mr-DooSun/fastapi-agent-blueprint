"""/admin/accounts: permission names and where the create form sits (#448)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("nicegui")

from nicegui import background_tasks, ui  # noqa: E402
from nicegui.client import Client  # noqa: E402
from nicegui.events import ClickEventArguments, handle_event  # noqa: E402
from nicegui.page import page as Page  # noqa: E402

from src._apps.admin.pages import accounts  # noqa: E402
from src._core.infrastructure.admin.audit import AuditResult  # noqa: E402
from src.admin_identity.domain.dtos.admin_identity_dto import (  # noqa: E402
    AdminIdentityDTO,
    AdminSessionDTO,
)
from src.admin_identity.domain.exceptions.admin_identity_exceptions import (  # noqa: E402
    AdminAccountGoneException,
    AdminPermissionsChangedException,
)
from tests.factories.admin_identity_factory import make_admin_identity_dto  # noqa: E402

_KEYS = ["accounts", "agents", "ai_usage", "audit_log", "old_key", "prompts"]


class _UseCase:
    def get_available_permission_keys(self) -> list[str]:
        return _KEYS

    async def list_admin_accounts(self) -> list[AdminIdentityDTO]:
        return [
            AdminIdentityDTO(
                id=1,
                username="ops",
                full_name="Ops",
                email="ops@example.com",
                password="x",
                created_at=datetime(2026, 1, 1),
                updated_at=datetime(2026, 1, 1),
                permissions=["ai_usage", "audit_log", "gone_key"],
            )
        ]


@pytest.fixture
async def rendered(monkeypatch):
    async def session(**_kwargs):
        return SimpleNamespace(user_id=1, username="ops")

    monkeypatch.setattr(accounts, "require_auth", session)
    monkeypatch.setattr("src._core.infrastructure.admin.auth.require_auth", session)
    monkeypatch.setattr(accounts, "get_admin_account_use_case", _UseCase)
    monkeypatch.setattr(accounts, "admin_layout", lambda *a, **k: None)
    monkeypatch.setattr(
        accounts,
        "page_configs",
        [SimpleNamespace(domain_name="ai_usage", display_name="AI Usage")],
    )
    with Client(Page("/_accounts_test")) as client:
        await accounts.accounts_page()
    # Returned outside the slot: an async fixture's teardown runs in another
    # task, where NiceGUI's slot stack is empty.
    return list(client.elements.values())


async def test_permissions_read_as_names_and_unknown_keys_as_stored(rendered):
    texts = [e.text for e in rendered if isinstance(e, ui.label)]
    boxes = [e.text for e in rendered if isinstance(e, ui.checkbox)]

    assert "Permissions: AI Usage, Audit Log, gone_key (unknown)" in texts
    assert boxes == [
        "Accounts",
        "Agents",
        "AI Usage",
        "Audit Log",
        "old_key",
        "Prompts",
    ]


@pytest.mark.usefixtures("rendered")  # for the page's stubs
async def test_an_account_with_unreadable_permissions_is_listed_and_marked():
    ops = (await _UseCase().list_admin_accounts())[0]
    broken = ops.model_copy(
        update={
            "username": "broken",
            "permissions": [],
            "permissions_malformed": True,
        }
    )

    async def nothing() -> None:
        return None

    session = AdminSessionDTO(user_id=1, username="ops")
    with Client(Page("/_malformed_test")) as client:
        accounts._render_admin_list([broken, ops], session, _KEYS, nothing)  # noqa: SLF001
    elements = list(client.elements.values())
    texts = [e.text for e in elements if isinstance(e, ui.label)]
    edits = [e for e in elements if e.props.get("icon") == "edit"]

    marked = "Permissions could not be read. Edit and save to set them again."
    assert texts.index("broken") < texts.index(marked) < texts.index("ops")
    assert texts.count(marked) == 1
    assert "Permissions: AI Usage, Audit Log, gone_key (unknown)" in texts
    assert len(edits) == 2


async def test_create_form_comes_before_the_account_list(rendered):
    form = next(i for i, e in enumerate(rendered) if isinstance(e, ui.expansion))
    card = next(i for i, e in enumerate(rendered) if isinstance(e, ui.card))
    children = rendered[form].parent_slot.children

    holder = rendered[card].parent_slot.parent
    assert children.index(rendered[form]) < children.index(holder)
    assert rendered[form].value is False  # collapsed, so the list stays in reach


async def test_create_still_saves_the_permission_keys(rendered, monkeypatch):
    saved: list[list[str]] = []

    async def create(_self, dto):
        saved.append(dto.permissions)
        raise RuntimeError("stop after capturing")

    async def quiet(*_args, **_kwargs):
        return None

    monkeypatch.setattr(_UseCase, "create_account", create, raising=False)
    monkeypatch.setattr(
        accounts, "get_audit_logger", lambda: SimpleNamespace(log=quiet)
    )
    monkeypatch.setattr(accounts.AdminErrorHandler, "handle", quiet)
    for field in (e for e in rendered if isinstance(e, ui.input)):
        field.set_value("new@example.com")
    button = next(
        e for e in rendered if isinstance(e, ui.button) and e.text == "Create"
    )
    await _click(button, monkeypatch)

    assert saved == [_KEYS]


class _Dialogs:
    """Drives the row's dialogs over an account that others can change meanwhile."""

    def __init__(self, rendered, monkeypatch) -> None:
        self.client = rendered[0].client
        self.stored: AdminIdentityDTO | None = None
        self.saves: list[dict] = []
        self.logged: list[dict] = []
        self.toasts: list[str] = []
        self.redrawn = 0
        self._monkeypatch = monkeypatch
        outer = self

        async def get_account(_self, admin_id, username):
            if outer.stored is None:
                raise AdminAccountGoneException()
            return outer.stored

        async def update(_self, **kwargs):
            outer.saves.append(kwargs)
            if outer.stored is None:
                raise AdminAccountGoneException()
            if set(kwargs["expected_permissions"]) != set(outer.stored.permissions):
                raise AdminPermissionsChangedException()
            outer.hold(*kwargs["permissions"])
            return outer.stored

        async def delete(_self, **_kwargs):
            deleted, outer.stored = outer.stored, None
            return deleted

        async def log(**kwargs):
            outer.logged.append(kwargs)

        def redraw(*_args, **_kwargs):
            outer.redrawn += 1

        monkeypatch.setattr(_UseCase, "get_account", get_account, raising=False)
        monkeypatch.setattr(_UseCase, "update_permissions", update, raising=False)
        monkeypatch.setattr(_UseCase, "delete_account", delete, raising=False)
        monkeypatch.setattr(
            accounts, "get_audit_logger", lambda: SimpleNamespace(log=log)
        )
        monkeypatch.setattr(accounts, "_render_admin_list", redraw)
        monkeypatch.setattr(
            ui, "notify", lambda message, **_: self.toasts.append(message)
        )

    def hold(self, *permissions: str) -> None:
        self.stored = make_admin_identity_dto(
            id=1, username="ops", permissions=list(permissions)
        )

    def boxes(self) -> dict[str, ui.checkbox]:
        """The boxes of the open dialog, by label."""
        return {
            e.text: e
            for dialog in self._all(ui.dialog)
            for e in dialog.descendants()
            if isinstance(e, ui.checkbox)
        }

    def ticked(self) -> list[str]:
        return [text for text, box in self.boxes().items() if box.value]

    def _all(self, kind) -> list:
        return [e for e in self.client.elements.values() if isinstance(e, kind)]

    async def press(self, label: str) -> None:
        button = next(
            e
            for e in reversed(self._all(ui.button))
            if label in (e.text, e.props.get("icon"))
        )
        await _click(button, self._monkeypatch)


@pytest.fixture
async def dialogs(rendered, monkeypatch) -> _Dialogs:
    dialogs = _Dialogs(rendered, monkeypatch)
    dialogs.hold("ai_usage", "gone_key")
    return dialogs


async def test_the_dialog_shows_the_permissions_stored_now(dialogs):
    """The list was drawn with ``audit_log``, which was revoked since."""
    await dialogs.press("edit")

    assert dialogs.ticked() == ["AI Usage", "gone_key"]
    texts = [e.text for e in dialogs._all(ui.label)]
    assert "Not used by this version" in texts


@pytest.mark.parametrize("ticked", [True, False])
async def test_a_key_this_version_does_not_use_stays_until_unticked(dialogs, ticked):
    await dialogs.press("edit")
    dialogs.boxes()["gone_key"].set_value(ticked)
    await dialogs.press("Save")

    saved = ["ai_usage", "gone_key"] if ticked else ["ai_usage"]
    assert dialogs.stored.permissions == saved
    [entry] = dialogs.logged
    assert entry["result"] == AuditResult.SUCCESS
    assert entry["before_state"] == {"permissions": ["ai_usage", "gone_key"]}
    assert entry["after_state"] == {"permissions": saved}


async def test_a_save_after_someone_elses_change_asks_to_review_first(dialogs):
    await dialogs.press("edit")
    dialogs.boxes()["Audit Log"].set_value(True)
    dialogs.hold("prompts")

    await dialogs.press("Save")

    assert dialogs.stored.permissions == ["prompts"]
    assert dialogs.toasts == [
        "Permissions changed since you opened this. Review and save again."
    ]
    assert dialogs.ticked() == ["Prompts"], "the boxes show what is stored now"
    assert dialogs.redrawn == 0, "redrawing the list would remove the dialog"
    [entry] = dialogs.logged
    assert entry["result"] == AuditResult.FAILURE
    assert entry["failure_reason"] == "ADMIN_PERMISSIONS_CHANGED"
    assert entry["before_state"] == {"permissions": ["prompts"]}

    dialogs.boxes()["Audit Log"].set_value(True)
    await dialogs.press("Save")

    assert set(dialogs.stored.permissions) == {"prompts", "audit_log"}
    entry = dialogs.logged[-1]
    assert entry["result"] == AuditResult.SUCCESS
    assert entry["before_state"] == {"permissions": ["prompts"]}
    assert dialogs.redrawn == 1


@pytest.mark.parametrize("gone", ["before the dialog", "before the save"])
async def test_an_account_that_is_gone_redraws_the_list(dialogs, gone):
    if gone == "before the save":
        await dialogs.press("edit")
    dialogs.stored = None

    await dialogs.press("edit" if gone == "before the dialog" else "Save")

    assert dialogs.toasts == ["This admin account no longer exists"]
    assert dialogs.redrawn == 1
    assert [e["failure_reason"] for e in dialogs.logged] == (
        ["ADMIN_ACCOUNT_GONE"] if gone == "before the save" else []
    )


async def test_a_removal_records_the_account_as_it_was_stored(dialogs):
    await dialogs.press("person_remove")
    dialogs.hold("prompts")

    await dialogs.press("Remove")

    [entry] = dialogs.logged
    assert entry["result"] == AuditResult.SUCCESS
    assert entry["before_state"]["permissions"] == ["prompts"]


async def test_removing_an_account_that_is_gone_removes_nothing(dialogs):
    await dialogs.press("person_remove")
    dialogs.stored = None

    await dialogs.press("Remove")

    [entry] = dialogs.logged
    assert entry["failure_reason"] == "ADMIN_ACCOUNT_GONE"
    assert entry["before_state"] is None
    assert dialogs.toasts == ["This admin account no longer exists"]
    assert dialogs.redrawn == 1


async def _click(button, monkeypatch) -> None:
    pending: list = []
    monkeypatch.setattr(
        background_tasks, "create_or_defer", lambda task, **_: pending.append(task)
    )
    with button.parent_slot:
        for listener in button._event_listeners.values():  # noqa: SLF001
            handle_event(
                listener.handler,
                ClickEventArguments(sender=button, client=button.client),
            )
    for task in pending:
        await task
