from collections.abc import Awaitable, Callable

from nicegui import ui

from src._core.infrastructure.admin import components as c
from src._core.infrastructure.admin.audit import (
    AdminAction,
    AuditResult,
    safe_user_snapshot,
)
from src._core.infrastructure.admin.audit.logger import get_audit_logger
from src._core.infrastructure.admin.auth import (
    authorize_action,
    get_admin_account_use_case,
    require_auth,
)
from src._core.infrastructure.admin.base_admin_page import BaseAdminPage
from src._core.infrastructure.admin.error_handler import (
    AdminErrorHandler,
    admin_error_boundary,
)
from src._core.infrastructure.admin.layout import admin_layout, button_loading
from src._core.infrastructure.admin.theme import AdminClasses
from src.admin_identity.domain.dtos.admin_identity_dto import (
    AdminIdentityDTO,
    AdminSessionDTO,
    CreateAdminAccountDTO,
)
from src.admin_identity.domain.exceptions.admin_identity_exceptions import (
    AdminAccountGoneException,
    AdminLastAccountsGuardException,
    AdminPermissionsChangedException,
    AdminSelfActionForbiddenException,
)

# page_configs is injected by bootstrap_admin() after discovery
page_configs: list[BaseAdminPage] = []

# The keys that belong to no domain, named as the sidebar names their pages.
_FIXED_PERMISSION_LABELS = {
    "accounts": "Accounts",
    "agents": "Agents",
    "audit_log": "Audit Log",
    "prompts": "Prompts",
}


def _permission_label(key: str) -> str:
    """The page a key opens, by name. An unknown key is shown as stored."""
    domains = {page.domain_name: page.display_name for page in page_configs}
    return {**domains, **_FIXED_PERMISSION_LABELS}.get(key, key)


@ui.page("/admin/accounts")
@admin_error_boundary(context="admin_accounts")
async def accounts_page():
    session = await require_auth(page_key="accounts")
    if session is None:
        return

    use_case = get_admin_account_use_case()
    all_keys = use_case.get_available_permission_keys()

    admin_layout(page_configs, current_domain="accounts", session=session)
    ui.label("Admin Accounts").classes("text-h5 q-mb-md")

    async def refresh_list():
        # Defensive: this also runs after a successful create/update/delete
        # (outside those callbacks' try blocks), so a refresh-time failure must
        # still route through the central handler rather than escaping uncaught.
        try:
            admins = await use_case.list_admin_accounts()
            admins_container.clear()
            with admins_container:
                _render_admin_list(admins, session, all_keys, refresh_list)
        except Exception as exc:  # noqa: BLE001 - delegated to AdminErrorHandler
            await AdminErrorHandler.handle(exc, context="admin_accounts_refresh")

    # ── Create admin form ──
    # Above the list, so adding an admin does not mean scrolling past them all.
    with ui.expansion("Create New Admin", icon="person_add").classes("w-full q-mb-md"):
        new_username = c.text_field("Username").classes("full-width")
        new_full_name = c.text_field("Full Name").classes("full-width")
        new_email = c.text_field("Email").classes("full-width")

        ui.label("Permissions").classes("text-subtitle2 q-mt-sm")
        perm_checkboxes: dict[str, ui.checkbox] = {}
        with ui.row().classes("q-gutter-sm"):
            for key in all_keys:
                perm_checkboxes[key] = ui.checkbox(_permission_label(key), value=True)

        temp_pw_label = ui.label("").classes("text-mono text-weight-bold q-mt-sm")
        temp_pw_label.set_visibility(False)

        async def create_account():
            # `ui.input().value` is `str | None`; the falsy guard below already
            # treats a blank field as missing, so coercing None to "" keeps the
            # same behaviour instead of relying on the widget never being None.
            username = (new_username.value or "").strip()
            full_name = (new_full_name.value or "").strip()
            email = (new_email.value or "").strip()
            if not (username and full_name and email):
                ui.notify("All fields are required", type="warning")
                return
            selected = [k for k, cb in perm_checkboxes.items() if cb.value]
            async with button_loading(create_btn):
                if not await authorize_action(
                    session,
                    page_key="accounts",
                    audit=AdminAction.ACCOUNT_CREATE,
                    audit_domain="user",
                ):
                    return
                try:
                    new_admin, temp_pw = await use_case.create_account(
                        CreateAdminAccountDTO(
                            username=username,
                            full_name=full_name,
                            email=email,
                            permissions=selected,
                        )
                    )
                except Exception as exc:  # noqa: BLE001 - delegated to handler
                    await get_audit_logger().log(
                        action=AdminAction.ACCOUNT_CREATE,
                        domain="user",
                        result=AuditResult.FAILURE,
                        failure_reason=getattr(exc, "error_code", None)
                        or type(exc).__name__,
                    )
                    await AdminErrorHandler.handle(exc, context="admin_account_create")
                    return

            await get_audit_logger().log(
                action=AdminAction.ACCOUNT_CREATE,
                domain="user",
                result=AuditResult.SUCCESS,
                record_id=str(new_admin.id),
                after_state=safe_user_snapshot(new_admin),
            )
            new_username.set_value("")
            new_full_name.set_value("")
            new_email.set_value("")
            msg = "Temp password for " + new_admin.username + " (copy now): " + temp_pw
            temp_pw_label.set_text(msg)
            temp_pw_label.set_visibility(True)
            ui.notify("Admin '" + new_admin.username + "' created", type="positive")
            await refresh_list()

        create_btn = (
            ui.button("Create", on_click=create_account)
            .props("color=primary")
            .classes("q-mt-sm")
        )

    admins_container = ui.column().classes("w-full q-gutter-sm")
    await refresh_list()


def _render_admin_list(
    admins: list[AdminIdentityDTO],
    session: AdminSessionDTO,
    all_keys: list[str],
    refresh_cb: Callable[[], Awaitable[None]],
) -> None:
    use_case = get_admin_account_use_case()
    requesting_admin_id = session.user_id

    for admin in admins:
        with ui.card().classes("w-full"):
            with ui.row().classes("items-center justify-between full-width"):
                with ui.column():
                    ui.label(admin.username).classes("text-weight-bold")
                    ui.label(admin.full_name).classes("text-caption")
                    ui.label(admin.email).classes(f"text-caption {AdminClasses.MUTED}")
                    flags = []
                    if admin.is_bootstrap_admin:
                        flags.append("bootstrap")
                    if admin.password_temporary:
                        flags.append("temp-pw")
                    if flags:
                        ui.label(", ".join(flags)).classes("text-caption text-warning")
                    if admin.permissions_malformed:
                        ui.label(
                            "Permissions could not be read. Edit and save to set "
                            "them again."
                        ).classes("text-caption text-negative")
                    else:
                        perms_text = (
                            ", ".join(
                                _permission_label(key)
                                + ("" if key in all_keys else " (unknown)")
                                for key in admin.permissions
                            )
                            or "(none)"
                        )
                        ui.label("Permissions: " + perms_text).classes("text-caption")

                with ui.row().classes("q-gutter-sm"):
                    # ── Edit permissions button ──
                    edit_btn = ui.button(icon="edit").props("flat round")
                    edit_btn.tooltip("Edit permissions")
                    edit_btn.on_click(
                        lambda _event, a=admin, b=edit_btn: _open_edit_dialog(
                            session, a, all_keys, b, refresh_cb
                        )
                    )

                    # ── Remove admin button ──
                    async def open_remove_confirm(a=admin):
                        # confirm_dialog owns loading + close/refresh ordering;
                        # on_confirm owns the work, audit, and notifications and
                        # returns success so the dialog closes + refreshes only
                        # then (stays open on failure).
                        async def _on_confirm(a=a) -> bool:
                            if not await authorize_action(
                                session,
                                page_key="accounts",
                                audit=AdminAction.ACCOUNT_DELETE,
                                audit_domain="user",
                                record_id=str(a.id),
                            ):
                                return False
                            success = gone = False
                            audit_failure_reason: str | None = None
                            # From the database: the list may be older.
                            stored: AdminIdentityDTO | None = None
                            try:
                                stored = await use_case.get_account(a.id, a.username)
                                stored = await use_case.delete_account(
                                    admin_id=a.id,
                                    username=a.username,
                                    requesting_admin_id=requesting_admin_id,
                                )
                                success = True
                            except AdminSelfActionForbiddenException as exc:
                                audit_failure_reason = exc.error_code
                                c.toast_error("Cannot remove your own account")
                            except AdminLastAccountsGuardException as exc:
                                audit_failure_reason = exc.error_code
                                c.toast_error(
                                    "Cannot remove the last accounts-permission holder"
                                )
                            except Exception as exc:  # noqa: BLE001 - delegated
                                gone = isinstance(exc, AdminAccountGoneException)
                                audit_failure_reason = (
                                    getattr(exc, "error_code", None)
                                    or type(exc).__name__
                                )
                                await c.report_error(
                                    exc, context="admin_account_delete"
                                )
                            await get_audit_logger().log(
                                action=AdminAction.ACCOUNT_DELETE,
                                domain="user",
                                result=AuditResult.SUCCESS
                                if success
                                else AuditResult.FAILURE,
                                record_id=str(a.id),
                                before_state=safe_user_snapshot(stored)
                                if stored
                                else None,
                                failure_reason=audit_failure_reason,
                            )
                            if success:
                                c.toast_success("Admin '" + a.username + "' removed")
                            # Gone also closes the dialog and redraws the list.
                            return success or gone

                        await c.confirm_dialog(
                            "Remove admin: " + a.username + "?",
                            "This action cannot be undone.",
                            on_confirm=_on_confirm,
                            on_success=refresh_cb,
                            danger=True,
                            confirm_label="Remove",
                        )

                    is_self = admin.id == requesting_admin_id
                    disable_prop = "disable" if is_self else ""
                    tooltip_msg = (
                        "Cannot remove own account" if is_self else "Remove admin"
                    )
                    ui.button(icon="person_remove", on_click=open_remove_confirm).props(
                        "flat round color=negative " + disable_prop
                    ).tooltip(tooltip_msg)


async def _open_edit_dialog(
    session: AdminSessionDTO,
    listed: AdminIdentityDTO,
    all_keys: list[str],
    edit_btn: ui.button,
    refresh_cb: Callable[[], Awaitable[None]],
) -> None:
    """Edit the account as stored now, which may differ from the list on the page."""
    use_case = get_admin_account_use_case()
    async with button_loading(edit_btn):
        if not await authorize_action(session, page_key="accounts"):
            return
        account = None
        try:
            account = await use_case.get_account(listed.id, listed.username)
        except Exception as exc:  # noqa: BLE001 - delegated to handler
            await AdminErrorHandler.handle(exc, context="admin_account_edit_open")
            if not isinstance(exc, AdminAccountGoneException):
                return
    if account is None:
        await refresh_cb()
    else:
        _draw_edit_dialog(session, account, all_keys, refresh_cb)


def _draw_edit_dialog(
    session: AdminSessionDTO,
    account: AdminIdentityDTO,
    all_keys: list[str],
    refresh_cb: Callable[[], Awaitable[None]],
) -> None:
    """``account`` is what the boxes show, and what a save expects to replace."""
    use_case = get_admin_account_use_case()
    boxes: dict[str, ui.checkbox] = {}

    def draw_boxes() -> None:
        boxes.clear()
        body.clear()
        with body:
            with ui.row().classes("q-gutter-sm"):
                for key in all_keys:
                    boxes[key] = ui.checkbox(
                        _permission_label(key), value=key in account.permissions
                    )
            unknown = [key for key in account.permissions if key not in all_keys]
            if unknown:
                ui.label("Not used by this version").classes("text-subtitle2 q-mt-sm")
                with ui.row().classes("q-gutter-sm"):
                    for key in unknown:
                        boxes[key] = ui.checkbox(key, value=True)

    async def save_perms() -> None:
        nonlocal account
        selected = [key for key, box in boxes.items() if box.value]
        failure: Exception | None = None
        async with button_loading(save_btn):
            if not await authorize_action(
                session,
                page_key="accounts",
                audit=AdminAction.PERMISSIONS_UPDATE,
                audit_domain="user",
                record_id=str(account.id),
            ):
                return
            before = account.permissions
            try:
                updated = await use_case.update_permissions(
                    admin_id=account.id,
                    username=account.username,
                    permissions=selected,
                    expected_permissions=account.permissions,
                    requesting_admin_id=session.user_id,
                )
            except Exception as exc:  # noqa: BLE001 - reported below
                failure = exc
                if isinstance(exc, AdminPermissionsChangedException):
                    # Show what is stored now, for the operator to review.
                    try:
                        account = await use_case.get_account(
                            account.id, account.username
                        )
                        before = account.permissions
                        draw_boxes()
                    except Exception as read_exc:  # noqa: BLE001 - reported below
                        failure = read_exc
                gone = isinstance(failure, AdminAccountGoneException)
                await get_audit_logger().log(
                    action=AdminAction.PERMISSIONS_UPDATE,
                    domain="user",
                    result=AuditResult.FAILURE,
                    record_id=str(account.id),
                    before_state=None if gone else {"permissions": before},
                    after_state={"permissions": selected},
                    failure_reason=getattr(failure, "error_code", None)
                    or type(failure).__name__,
                )
                if isinstance(failure, AdminLastAccountsGuardException):
                    ui.notify(
                        "Cannot remove the last accounts-permission holder",
                        type="negative",
                    )
                else:
                    await AdminErrorHandler.handle(
                        failure, context="admin_account_update_permissions"
                    )
                if not gone:
                    return
            else:
                await get_audit_logger().log(
                    action=AdminAction.PERMISSIONS_UPDATE,
                    domain="user",
                    result=AuditResult.SUCCESS,
                    record_id=str(account.id),
                    before_state={"permissions": before},
                    after_state={"permissions": updated.permissions},
                )
                ui.notify("Permissions updated", type="positive")
        dlg.close()
        await refresh_cb()

    with c.action_dialog("Edit permissions: " + account.username) as (dlg, _card):
        body = ui.column().classes("w-full")
        draw_boxes()
        with ui.row().classes("q-mt-md justify-end q-gutter-sm"):
            ui.button("Cancel", on_click=dlg.close).props("flat")
            save_btn = ui.button("Save", on_click=save_perms).props("color=primary")
