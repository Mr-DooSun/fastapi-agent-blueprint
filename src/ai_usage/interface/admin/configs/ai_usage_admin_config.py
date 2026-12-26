from __future__ import annotations

from src._core.infrastructure.admin.base_admin_page import ColumnConfig, HeaderLink
from src._core.infrastructure.admin.theme import AdminMetrics
from src.ai_usage.interface.admin.pages.ai_usage_rendering import AiUsageAdminPage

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
            field_name="duration_ms",
            header_name="Duration (ms)",
            hidden=True,
            count=True,
        ),
        # Per-column AG Grid filter applies to the CURRENTLY-LOADED page only
        # (client-side). Cross-page guardrail observability is served by the
        # server-side `/v1/usage?guardrailTriggered=` API filter (#197 Phase 5).
        ColumnConfig(
            field_name="guardrail_triggered", header_name="Guardrail", width=120
        ),
        ColumnConfig(
            field_name="input_tokens",
            header_name="Input Tokens",
            hidden=True,
            count=True,
        ),
        ColumnConfig(
            field_name="output_tokens",
            header_name="Output Tokens",
            hidden=True,
            count=True,
        ),
        ColumnConfig(
            field_name="total_tokens",
            header_name="Tokens",
            width=AdminMetrics.GRID_COUNT_COL_WIDTH,
            count=True,
        ),
        ColumnConfig(
            field_name="requests",
            header_name="Requests",
            width=AdminMetrics.GRID_COUNT_COL_WIDTH,
            count=True,
        ),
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
        ColumnConfig(
            field_name="occurred_at", header_name="Occurred At (UTC)", width=190
        ),
        ColumnConfig(
            field_name="created_at", header_name="Created At (UTC)", width=190
        ),
    ],
    searchable_fields=["call_id", "request_id", "org_id", "agent_name", "model"],
    sortable_fields=["id", "occurred_at", "created_at", "total_tokens"],
    default_sort_field="id",
    default_sort_order="desc",
    readonly=True,
    header_links=[HeaderLink("Summary", "/admin/ai_usage/summary", "insights")],
)
