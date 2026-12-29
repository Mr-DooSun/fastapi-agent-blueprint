from __future__ import annotations

from typing import Any, Protocol, cast

from nicegui import ui

from src._core.domain.validation import has_unqueryable_text_chars
from src._core.infrastructure.admin import components as c
from src._core.infrastructure.admin.auth import require_auth
from src._core.infrastructure.admin.base_admin_page import BaseAdminPage
from src._core.infrastructure.admin.error_handler import admin_error_boundary
from src._core.infrastructure.admin.formatting import COUNT_FORMATTER, format_value
from src._core.infrastructure.admin.layout import admin_layout
from src._core.infrastructure.admin.theme import (
    EMPTY_DISPLAY,
    AdminClasses,
    AdminMetrics,
)
from src.ai_usage.domain.dtos.ai_usage_dto import (
    AiUsageByOrgDTO,
    AiUsageCallNodeDTO,
    AiUsageCallTreeDTO,
    AiUsageSummaryDTO,
)
from src.ai_usage.interface.admin.configs.ai_usage_admin_config import (
    ai_usage_admin_page,
)

# page_configs is injected by bootstrap_admin() after discovery
page_configs: list[BaseAdminPage] = []

# The page draws every call it reads, and nothing bounds how many calls share a
# request ID: a client may send the same X-Request-ID each time.
_MAX_CALLS = 500
# Up to this many rows the grid is as tall as its content; above it, it scrolls.
_MAX_FULL_HEIGHT_ROWS = 20

# Short enough to stay readable on a phone; the page explains each one it uses.
_PARENT_MARKS = {"ok": "", "missing": " (parent missing)", "loop": " (parent loop)"}
_PARENT_NOTES = {
    "missing": "“Parent missing”: the call that started it is not among these calls.",
    "loop": "“Parent loop”: its parent links lead back to itself.",
}


class _UsageSummaryService(Protocol):
    """The one method this page needs, declared where it is needed.

    ``BaseAdminPage._get_service()`` returns ``AdminCrudServiceProtocol``, which
    is deliberately scoped to what ``BaseAdminPage`` itself uses — so a
    domain-specific reader like ``get_usage_summary`` is not on it, and calling it
    is an attribute error to a type checker.

    A narrow local Protocol rather than a ``cast`` to ``AiUsageService``: admin
    pages must not import domain services (architecture-review-checklist §7,
    security-checklist §2), and widening the shared CRUD protocol would couple it
    to one domain's needs. Declaring the return types also means the field access
    below is checked rather than untyped.
    """

    async def get_usage_summary(
        self,
    ) -> tuple[AiUsageSummaryDTO, list[AiUsageByOrgDTO]]: ...


class _CallTreeService(Protocol):
    """Same reasoning as ``_UsageSummaryService``."""

    async def get_request_call_tree(
        self, *, request_id: str, limit: int
    ) -> AiUsageCallTreeDTO: ...


# The summary row for calls recorded without an org.
_NO_ORG = "(no org)"


@ui.page("/admin/ai_usage")
@admin_error_boundary(context="ai_usage_list")
async def ai_usage_list_page(page: int = 1, search: str = "") -> None:
    session = await require_auth(page_key="ai_usage")
    if session is None:
        return
    admin_layout(page_configs, current_domain="ai_usage", session=session)
    await ai_usage_admin_page.render_list(page=page, search=search)


@ui.page("/admin/ai_usage/summary")
@admin_error_boundary(context="ai_usage_summary")
async def ai_usage_summary_page() -> None:
    session = await require_auth(page_key="ai_usage")
    if session is None:
        return
    admin_layout(page_configs, current_domain="ai_usage", session=session)
    c.page_header("AI Usage Summary")

    try:
        service = cast(_UsageSummaryService, ai_usage_admin_page._get_service())
        summary, by_org = await service.get_usage_summary()
    except Exception as exc:  # noqa: BLE001 - delegated to AdminErrorHandler
        await c.report_error(exc, context="ai_usage_summary")
        return

    with ui.row().classes("q-gutter-md q-mb-md"):
        c.stat_card(
            "Calls", format_value(summary.call_count, count=True), icon="smart_toy"
        )
        c.stat_card(
            "Requests",
            format_value(summary.request_count, count=True),
            icon="swap_horiz",
        )
        c.stat_card(
            "Tokens", format_value(summary.total_tokens, count=True), icon="toll"
        )
        c.stat_card(
            "Input", format_value(summary.input_tokens, count=True), icon="input"
        )
        c.stat_card(
            "Output", format_value(summary.output_tokens, count=True), icon="output"
        )

    rows = [{**item.model_dump(), "org_id": item.org_id or _NO_ORG} for item in by_org]
    c.data_grid(
        [
            {"headerName": "Org", "field": "org_id"},
            *(
                {
                    "headerName": name,
                    "field": field,
                    "valueFormatter": COUNT_FORMATTER,
                    "minWidth": AdminMetrics.GRID_COUNT_COL_WIDTH,
                }
                for name, field in (
                    ("Calls", "call_count"),
                    ("Requests", "request_count"),
                    ("Tokens", "total_tokens"),
                    ("Input", "input_tokens"),
                    ("Output", "output_tokens"),
                    ("Cache Read", "cache_read_tokens"),
                    ("Cache Write", "cache_write_tokens"),
                    ("Reasoning", "reasoning_tokens"),
                )
            ),
        ],
        rows,
        compact=True,
    )


# ``:path`` because an ID is whatever its caller recorded, a slash included.
@ui.page("/admin/ai_usage/request/{request_id:path}")
@admin_error_boundary(context="ai_usage_request")
async def ai_usage_request_page(request_id: str) -> None:
    """How one request ran: its agent calls as a tree (#457, ADR 067)."""
    session = await require_auth(page_key="ai_usage")
    if session is None:
        return
    admin_layout(page_configs, current_domain="ai_usage", session=session)
    c.page_header("Request call tree", back_to="/admin/ai_usage")
    c.field_row("Request ID", request_id)

    # PostgreSQL text cannot hold NUL and lone surrogates have no UTF-8 form;
    # no stored request ID can carry them, so skip the query (#555).
    if has_unqueryable_text_chars(request_id):
        tree = AiUsageCallTreeDTO(nodes=[], total_calls=0)
    else:
        try:
            service = cast(_CallTreeService, ai_usage_admin_page._get_service())
            tree = await service.get_request_call_tree(
                request_id=request_id, limit=_MAX_CALLS
            )
        except Exception as exc:  # noqa: BLE001 - delegated to AdminErrorHandler
            await c.report_error(exc, context="ai_usage_request")
            return

    if not tree.nodes:
        with c.empty_state():
            ui.label("No agent call is recorded for this request ID.")
        return

    shown = len(tree.nodes)
    if shown < tree.total_calls:
        note = (
            f"Showing the latest {shown} of {tree.total_calls} calls. "
            "The AI Usage list has the rest: search for this request ID."
        )
    else:
        note = f"{shown} call{'' if shown == 1 else 's'}."
    marks = {node.parent_link for node in tree.nodes}
    notes = [f"{note} A call is listed below the call that started it."]
    notes += [text for mark, text in _PARENT_NOTES.items() if mark in marks]
    for text in notes:
        ui.label(text).classes(f"text-caption {AdminClasses.MUTED}")
    c.data_grid(
        [
            {"headerName": "Agent", "field": "agent", "minWidth": 250},
            {"headerName": "Status", "field": "status", "width": 110},
            {
                "headerName": "Tokens",
                "field": "tokens",
                "width": 120,
                "valueFormatter": COUNT_FORMATTER,
            },
            {
                "headerName": "Duration (ms)",
                "field": "duration_ms",
                "width": 125,
                "valueFormatter": COUNT_FORMATTER,
            },
            {"headerName": "Prompt", "field": "prompt", "minWidth": 160},
            {"headerName": "Prompt version", "field": "prompt_version", "width": 135},
            {"headerName": "Started (UTC)", "field": "started", "width": 200},
        ],
        [_call_row(node) for node in tree.nodes],
        auto_height=shown <= _MAX_FULL_HEIGHT_ROWS,
        row_click_to=lambda row: f"/admin/ai_usage/{row['id']}",
        # Sorting or filtering would tear children from their parents.
        default_col_def={"sortable": False, "filter": False},
        selection=None,
    )


def _call_row(node: AiUsageCallNodeDTO) -> dict[str, Any]:
    call = node.call
    # Em spaces: the browser collapses ordinary ones.
    indent = "\u2003" * node.depth + "└ " if node.depth else ""
    if call.prompt_version:
        prompt_version = call.prompt_version
    else:
        prompt_version = (
            "Code default" if call.prompt_source == "inline" else EMPTY_DISPLAY
        )
    return {
        "id": call.id,
        "agent": f"{indent}{call.agent_name}{_PARENT_MARKS[node.parent_link]}",
        "status": call.status,
        "tokens": call.total_tokens,
        "duration_ms": call.duration_ms,
        "prompt": call.prompt_name or EMPTY_DISPLAY,
        "prompt_version": prompt_version,
        "started": call.occurred_at.isoformat(sep=" ", timespec="milliseconds"),
    }


@ui.page("/admin/ai_usage/{record_id}")
@admin_error_boundary(context="ai_usage_detail")
async def ai_usage_detail_page(record_id: int) -> None:
    session = await require_auth(page_key="ai_usage")
    if session is None:
        return
    admin_layout(page_configs, current_domain="ai_usage", session=session)
    await ai_usage_admin_page.render_detail(record_id=record_id)
