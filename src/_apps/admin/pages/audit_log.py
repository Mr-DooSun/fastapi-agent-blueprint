"""``/admin/audit-log`` query UI (#206 Phase 2).

Operator surface for the audit log persisted by #196 Phase 1: a filter bar
(username, action, domain, result, date range) + paginated AG Grid summary
list + row-click detail dialog with before/after JSON viewer + correlation
ID copy button.

This page deliberately does NOT call ``AuditLogger.log`` itself — viewing the
audit log is not an event we want to write into the audit log (self-loop).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from nicegui import ui

from src._core.domain.validation import search_term_problem
from src._core.infrastructure.admin import components as c
from src._core.infrastructure.admin.audit import (
    AdminAction,
    AuditLogFilter,
    AuditLogRecordDTO,
    AuditLogSummaryDTO,
    AuditResult,
)
from src._core.infrastructure.admin.audit.logger import get_audit_repository
from src._core.infrastructure.admin.auth import authorize_action, require_auth
from src._core.infrastructure.admin.base_admin_page import BaseAdminPage
from src._core.infrastructure.admin.error_handler import (
    AdminErrorHandler,
    admin_error_boundary,
)
from src._core.infrastructure.admin.formatting import format_timestamp
from src._core.infrastructure.admin.layout import admin_layout, button_loading
from src._core.infrastructure.admin.theme import AdminClasses

# Injected by bootstrap_admin() after discovery (mirrors accounts.py).
page_configs: list[BaseAdminPage] = []

_PAGE_SIZE = 50
_LOAD_FAILED = "Could not load the audit log. Press Apply to try again."
_INVALID_DATE = "Invalid date. Use e.g. 2026-12-31 or 2026-12-31T23:59:59+09:00"


@ui.page("/admin/audit-log")
@admin_error_boundary(context="audit_log")
async def audit_log_page() -> None:
    session = await require_auth(page_key="audit_log")
    if session is None:
        return

    admin_layout(page_configs, current_domain="audit_log", session=session)
    ui.label("Audit Log").classes("text-h5 q-mb-md")

    # Mutable page-state shared across the filter callbacks. Kept on a dict
    # (not nonlocal scalars) so each closure can read the current value.
    state: dict[str, Any] = {"page": 1, "total": 0}

    # ── Filter bar ──────────────────────────────────────────────────────────
    with ui.row().classes("q-gutter-md q-mb-md items-end"):
        username_input = c.text_field("Username contains").classes("w-40")
        action_select = c.select_field(
            "Action",
            {a.value: a.value for a in AdminAction},
            value=[],
            multiple=True,
            use_chips=True,
        ).classes("w-56")
        domain_input = c.text_field("Domain (comma-sep)").classes("w-44")
        result_toggle = ui.toggle(
            {"": "All", "SUCCESS": "Success", "FAILURE": "Failure"}, value=""
        )
        # One group, so a short line moves both and never leaves Until alone.
        # It stacks only where the two do not fit side by side.
        with ui.row().classes("items-end"):
            # Wide enough to read back a time with microseconds and an offset,
            # as in 2026-12-31T23:59:59.999999+09:00. The cap is on the viewport:
            # the rows around size to their content, so max-w-full caps nothing.
            date_width = "w-80 max-w-[calc(100vw-2rem)]"
            since_input = c.text_field("Since (ISO)").classes(date_width)
            until_input = c.text_field("Until (ISO)").classes(date_width)
        apply_btn = ui.button("Apply", on_click=lambda: _apply()).props("color=primary")

    # Stays until a load succeeds; a notice alone would fade and leave no trace.
    load_error = ui.label(_LOAD_FAILED).classes("text-negative")
    load_error.set_visibility(False)
    grid_container = ui.column().classes("w-full")
    pagination_container = ui.column().classes("w-full")
    # Outside the table, which a load redraws: a detail opened during a load stays.
    detail_container = ui.column()

    for checked_input in (username_input, domain_input, since_input, until_input):
        checked_input.on_value_change(lambda e: setattr(e.sender, "error", None))

    def _build_filter() -> AuditLogFilter | None:
        """The filter as typed, or ``None`` after marking each invalid field."""
        dates: list[datetime | None] = []
        for date_input in (since_input, until_input):
            try:
                dates.append(_parse_iso(date_input.value))
            except ValueError:
                date_input.error = _INVALID_DATE
        username = username_input.value or ""
        domains = tuple(
            d.strip() for d in (domain_input.value or "").split(",") if d.strip()
        )
        refused = False
        # Both reach the database as text a person typed.
        for text_input, terms in (
            (username_input, (username,)),
            (domain_input, domains),
        ):
            problem = next(filter(None, map(search_term_problem, terms)), None)
            if problem:
                text_input.error = problem
                refused = True
        if refused or len(dates) < 2:
            return None
        since, until = dates
        actions = tuple(AdminAction(a) for a in (action_select.value or []))
        return AuditLogFilter(
            username_like=(username or None),
            actions=actions,
            domains=domains,
            result=AuditResult(result_toggle.value) if result_toggle.value else None,
            since=since,
            until=until,
        )

    # The filter, page number, total and table always describe the same load: the
    # last one that succeeded. The filter changes only through Apply, so paging
    # does not pick up what has been typed since.
    state["filter"] = AuditLogFilter()
    loading = False

    async def _load(filter_vo: AuditLogFilter, page: int) -> None:
        nonlocal loading
        # One load at a time. A click can be on its way before the browser learns
        # that the buttons are disabled.
        if loading:
            return
        loading = True
        for element in pagination_container.descendants():
            if isinstance(element, ui.button):
                element.disable()
        drawing = False
        try:
            async with button_loading(apply_btn):
                if not await authorize_action(session, page_key="audit_log"):
                    return
                repo = get_audit_repository()
                rows, total = [], 0
                for attempt in range(3):
                    rows, total = await repo.list_filtered(
                        filter_vo, page=page, page_size=_PAGE_SIZE
                    )
                    if page <= _max_page(total):
                        break
                    # Entries were removed since the last load: show the last
                    # page there is. Should they go on vanishing, the first page
                    # is never past the end.
                    page = _max_page(total) if attempt == 0 else 1
            # The page was reloaded or closed: there is nothing to draw on.
            if grid_container.is_deleted:
                return
            drawing = True
            grid_container.clear()
            with grid_container:
                ui.label(f"Total: {total}").classes("text-caption")
                ui.label(_describe_filter(filter_vo)).classes(
                    "text-caption wrap-anywhere"
                )
                _render_grid(rows, _show_detail)
        except Exception as exc:  # noqa: BLE001 - delegated to AdminErrorHandler
            if drawing:
                grid_container.clear()
            load_error.set_visibility(True)
            await _report(exc, "audit_log")
            if grid_container.is_deleted:
                return
        else:
            state.update(filter=filter_vo, page=page, total=total)
            load_error.set_visibility(False)
        finally:
            loading = False
        # Not reached when the load is cancelled, so nothing is drawn then.
        _draw_pagination()

    async def _report(exc: Exception, context: str) -> None:
        """Report a failure; with the page gone it can only be logged."""
        if grid_container.is_deleted:
            AdminErrorHandler.log_error(exc, context=context)
        else:
            await AdminErrorHandler.handle(exc, context=context)

    def _draw_pagination() -> None:
        pagination_container.clear()
        with pagination_container:
            c.pagination(
                current=state["page"],
                total_pages=_max_page(state["total"]),
                on_prev=_go_prev,
                on_next=_go_next,
            )

    async def _apply() -> None:
        filter_vo = _build_filter()
        if filter_vo is not None:
            await _load(filter_vo, 1)

    async def _go_prev() -> None:
        if state["page"] > 1:
            await _load(state["filter"], state["page"] - 1)

    async def _go_next() -> None:
        if state["page"] < _max_page(state["total"]):
            await _load(state["filter"], state["page"] + 1)

    detail_loading = False
    detail_dialog: ui.dialog | None = None

    async def _show_detail(audit_id: int) -> None:
        nonlocal detail_loading, detail_dialog
        # A double-click is two row clicks: one detail at a time.
        if detail_loading or (detail_dialog is not None and detail_dialog.value):
            return
        detail_loading = True
        try:
            if not await authorize_action(session, page_key="audit_log"):
                return
            repo = get_audit_repository()
            dto = await repo.get_by_id(audit_id)
            if detail_container.is_deleted:
                return
            if dto is None:
                ui.notify("Audit entry not found", type="warning")
                return
            # The dialogs of earlier rows are closed by now.
            detail_container.clear()
            with detail_container:
                detail_dialog = _open_detail_dialog(dto)
        except Exception as exc:  # noqa: BLE001 - delegated to AdminErrorHandler
            await _report(exc, "audit_log_detail")
        finally:
            detail_loading = False

    # The page is sent before the first load: a page not built within 3 seconds
    # is cancelled and reloaded, which would start the same slow query again.
    with ui.row().classes("items-center q-gutter-sm") as first_load:
        ui.spinner()
        ui.label("Loading audit log...")
    await ui.context.client.connected()
    if first_load.is_deleted:  # left before the browser connected
        return
    await _load(state["filter"], state["page"])
    if not first_load.is_deleted:
        first_load.delete()


# ── Helpers ─────────────────────────────────────────────────────────────────


def _max_page(total: int) -> int:
    return max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)


def _parse_iso(value: str | None) -> datetime | None:
    """An ISO-8601 value in UTC, ``None`` when empty. Raises ``ValueError``.

    A value without a zone is taken as UTC.
    """
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed
    try:
        return parsed.astimezone(UTC)
    except OverflowError as exc:  # e.g. year 1 with a positive offset
        raise ValueError(value) from exc


def _exact_time(value: datetime) -> str:
    """Like ``format_timestamp``, keeping the fraction of a second a bound has."""
    fraction = f".{value.microsecond:06d}" if value.microsecond else ""
    return format_timestamp(value) + fraction


def _describe_filter(filter_vo: AuditLogFilter) -> str:
    """The applied filter, as the line above the table states it."""
    parts = []
    if filter_vo.username_like:
        parts.append(f'username contains "{filter_vo.username_like}"')
    if filter_vo.actions:
        parts.append("action " + ", ".join(a.value for a in filter_vo.actions))
    if filter_vo.domains:
        parts.append("domain " + ", ".join(filter_vo.domains))
    if filter_vo.result is not None:
        parts.append(f"result {filter_vo.result.value}")
    if filter_vo.since is not None:
        parts.append(f"since {_exact_time(filter_vo.since)} UTC")
    if filter_vo.until is not None:
        parts.append(f"before {_exact_time(filter_vo.until)} UTC")
    return "Showing: " + ("; ".join(parts) or "all entries")


def _label(value: AdminAction | AuditResult | str) -> str:
    """The stored text; marked when this version does not know the value."""
    if isinstance(value, (AdminAction, AuditResult)):
        return value.value
    return f"{value} (unknown)"


def _render_grid(
    rows: list[AuditLogSummaryDTO],
    show_detail_cb,
) -> None:
    async def _on_row_clicked(event) -> None:
        audit_id = event.args.get("data", {}).get("id")
        if isinstance(audit_id, int):
            await show_detail_cb(audit_id)

    # Wider only when a row needs it, so "(unknown)" is not cut off.
    unknown_action = any(not isinstance(r.action, AdminAction) for r in rows)
    unknown_result = any(not isinstance(r.result, AuditResult) for r in rows)

    columns = [
        {"headerName": "Time (UTC)", "field": "created_at", "width": 200},
        {"headerName": "User", "field": "admin_username", "width": 140},
        {
            "headerName": "Action",
            "field": "action",
            "width": 280 if unknown_action else 160,
            "tooltipField": "action",
        },
        {"headerName": "Domain", "field": "domain", "width": 100},
        {"headerName": "Record", "field": "record_id", "width": 100},
        {
            "headerName": "Result",
            "field": "result",
            "width": 170 if unknown_result else 100,
            "tooltipField": "result",
        },
        {"headerName": "Reason", "field": "failure_reason", "width": 180},
        {"headerName": "IP", "field": "ip_address", "width": 130},
    ]
    # A row goes to the browser, so it holds only the fields of the columns and
    # ``id``, by which a row click opens the detail.
    sent = {column["field"] for column in columns} | {"id"}
    row_data = [
        {
            **r.model_dump(mode="json", include=sent),
            "action": _label(r.action),
            "result": _label(r.result),
            "created_at": format_timestamp(r.created_at) if r.created_at else None,
        }
        for r in rows
    ]

    c.data_grid(
        columns,
        row_data,
        on_row_click=_on_row_clicked,
    )


def _open_detail_dialog(dto: AuditLogRecordDTO) -> ui.dialog:
    with c.action_dialog(
        f"#{dto.id} · {_label(dto.action)} · {_label(dto.result)}",
        width="800px",
        subtitle=f"{dto.admin_username} · "
        + (f"{format_timestamp(dto.created_at)} UTC" if dto.created_at else ""),
    ) as (dlg, _card):
        if dto.correlation_id:
            with ui.row().classes("items-center q-gutter-sm q-mb-sm"):
                ui.label(f"Correlation: {dto.correlation_id}").classes("text-caption")
                ui.button(
                    "Copy",
                    on_click=lambda cid=dto.correlation_id: ui.run_javascript(
                        f"navigator.clipboard.writeText({json.dumps(cid)})"
                    ),
                ).props("flat dense size=sm")
        if dto.ip_address:
            ui.label(f"IP: {dto.ip_address}").classes("text-caption")
        if dto.record_id:
            ui.label(f"Record: {dto.record_id}").classes("text-caption")
        if dto.failure_reason:
            ui.label(f"Failure reason: {dto.failure_reason}").classes(
                "text-negative text-caption q-mb-sm"
            )
        ui.separator()
        with ui.row().classes("w-full q-gutter-md q-mt-sm"):
            _render_state("Before", dto.before_state)
            _render_state("After", dto.after_state)
        ui.button("Close", on_click=dlg.close).props("color=primary").classes("q-mt-md")
    return dlg


def _render_state(title: str, value: dict | None) -> None:
    """One Before / After column. An absent state is text, not highlighted JSON."""
    with ui.column().classes("col"):
        ui.label(title).classes("text-subtitle2")
        state = _safe_json(value)
        if state is None:
            ui.label("(none)").classes(AdminClasses.MUTED)
        else:
            ui.code(state, language="json").classes("w-full")


def _safe_json(value: dict | None) -> str | None:
    if value is None:
        return None
    return json.dumps(value, indent=2, ensure_ascii=False)
