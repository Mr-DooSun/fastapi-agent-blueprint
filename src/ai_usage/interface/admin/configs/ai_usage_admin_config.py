from __future__ import annotations

from urllib.parse import quote

from nicegui import ui

from src._core.infrastructure.admin import components as c
from src._core.infrastructure.admin.base_admin_page import (
    BaseAdminPage,
    ColumnConfig,
    HeaderLink,
)


def call_tree_path(request_id: str) -> str:
    """The call-tree page of one request. The ID comes from callers, so quote it."""
    return f"/admin/ai_usage/request/{quote(request_id, safe='')}"


class AiUsageAdminPage(BaseAdminPage):
    """The standard pages, with the request ID leading to the call tree (#457)."""

    def render_grid(self, dtos: list) -> None:
        c.data_grid(
            self.build_column_defs(),
            self.build_row_data(dtos, self.get_masked_field_names()),
            row_click_to=lambda row: f"/admin/{self.domain_name}/{row['id']}",
            link_columns={"request_id": call_tree_path},
        )

    def render_detail_card(self, dto) -> None:
        if dto.request_id:
            ui.link("View all calls of this request", call_tree_path(dto.request_id))
        super().render_detail_card(dto)


ai_usage_admin_page = AiUsageAdminPage(
    domain_name="ai_usage",
    display_name="AI Usage",
    icon="query_stats",
    columns=[
        ColumnConfig(field_name="id", header_name="ID", width=80),
        ColumnConfig(field_name="call_id", header_name="Call ID", searchable=True),
        ColumnConfig(
            field_name="request_id", header_name="Request ID", searchable=True
        ),
        ColumnConfig(field_name="org_id", header_name="Org", searchable=True),
        ColumnConfig(field_name="agent_name", header_name="Agent", searchable=True),
        ColumnConfig(field_name="provider", header_name="Provider"),
        ColumnConfig(field_name="model", header_name="Model", searchable=True),
        ColumnConfig(field_name="status", header_name="Status", width=120),
        # ``hidden`` = shown on the detail view only; the grid is wide already.
        ColumnConfig(field_name="error_code", header_name="Error Code", hidden=True),
        ColumnConfig(
            field_name="duration_ms", header_name="Duration (ms)", hidden=True
        ),
        # Per-column AG Grid filter applies to the CURRENTLY-LOADED page only
        # (client-side). Cross-page guardrail observability is served by the
        # server-side `/v1/usage?guardrailTriggered=` API filter (#197 Phase 5).
        ColumnConfig(
            field_name="guardrail_triggered", header_name="Guardrail", width=120
        ),
        ColumnConfig(
            field_name="input_tokens", header_name="Input Tokens", hidden=True
        ),
        ColumnConfig(
            field_name="output_tokens", header_name="Output Tokens", hidden=True
        ),
        ColumnConfig(field_name="total_tokens", header_name="Tokens", width=120),
        ColumnConfig(field_name="requests", header_name="Requests", width=120),
        ColumnConfig(field_name="provider_cost_amount", header_name="Provider Cost"),
        ColumnConfig(field_name="provider_cost_currency", header_name="Currency"),
        ColumnConfig(field_name="provider_cost_source", header_name="Cost Source"),
        ColumnConfig(field_name="prompt_name", header_name="Prompt"),
        ColumnConfig(field_name="prompt_version", header_name="Prompt Version"),
        ColumnConfig(field_name="prompt_source", header_name="Prompt Source"),
        ColumnConfig(
            field_name="external_prompt_ref",
            header_name="External Prompt Ref",
            hidden=True,
        ),
        ColumnConfig(field_name="trace_id", header_name="Trace ID", hidden=True),
        ColumnConfig(field_name="occurred_at", header_name="Occurred At"),
        ColumnConfig(field_name="created_at", header_name="Created At"),
    ],
    searchable_fields=["call_id", "request_id", "org_id", "agent_name", "model"],
    sortable_fields=["id", "occurred_at", "created_at", "total_tokens"],
    default_sort_field="id",
    default_sort_order="desc",
    readonly=True,
    header_links=[HeaderLink("Summary", "/admin/ai_usage/summary", "insights")],
)
