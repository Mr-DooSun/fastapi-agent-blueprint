"""Data-display builders for the admin design system (#193 follow-up).

``data_grid`` is the single place that turns column defs + row data into an
AG Grid with the admin theme + shared defaults. Masking / formatting / column
selection stay in the caller (e.g. BaseAdminPage) — this builder only renders.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping
from decimal import Decimal
from typing import Any

from nicegui import ui

from src._core.infrastructure.admin.formatting import format_amount
from src._core.infrastructure.admin.navigation import navigate_to
from src._core.infrastructure.admin.theme import AdminClasses, AdminMetrics

_SHARED_DEFAULT_COL_DEF: dict[str, Any] = {
    "resizable": True,
    "filter": True,
    "sortable": True,
}

# Measured on AG Grid v33 quartz in the NiceGUI embed at our ``rowHeight``:
# ``.ag-header`` is 49px and the root wrapper carries a 1px border top+bottom.
# ``49 + 8 * 36 + 2 = 339`` matched the measured ``.ag-root-wrapper`` height
# exactly, which is what makes the derived height below reliable rather than a
# guess. Re-measure if the grid theme or ``GRID_ROW_HEIGHT`` changes.
_GRID_HEADER_HEIGHT = 49
_GRID_BORDER_HEIGHT = 2

# The only event keys a click handler receives (#448 D1). NiceGUI forwards a
# curated AG Grid event that includes `context`, and on rowClicked that is the
# grid's internal bean context — a circular object. Serialising it threw
# `Converting circular structure to JSON` in the browser and the client dropped
# its connection instead of running the handler. Naming the keys makes NiceGUI
# filter them *before* JSON.stringify, so `context` never reaches it. Every click
# listener this builder registers goes through this allowlist.
_CLICK_EVENT_ARGS = ["data", "rowIndex", "rowId", "colId", "value", "selected"]


def _sized_columns(column_defs: list[dict], col_def: dict) -> list[dict]:
    """Give every column a width the grid cannot squeeze it below (#448 D2/D3).

    A column with its own ``width`` keeps it, and one without fills the spare
    room down to ``GRID_MIN_COL_WIDTH``. When every column is fixed, each flexes
    in proportion to its width, so a wide screen has no gap on the right and a
    narrow one scrolls. Caller dicts are copied, never mutated.
    """
    if "flex" in col_def:
        return column_defs

    columns = [
        dict(column)
        if "width" in column or "flex" in column
        else {"flex": 1, "minWidth": AdminMetrics.GRID_MIN_COL_WIDTH, **column}
        for column in column_defs
    ]
    if any("flex" in column for column in columns):
        return columns

    for column in columns:
        width = column.pop("width")
        column["flex"] = width
        column.setdefault("minWidth", width)
    return columns


def _with_typed_values(
    columns: list[dict], rows: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Columns and rows with booleans and amounts written for people (#448).

    A column is typed by its values: all ``bool`` shows Yes / No, all ``Decimal``
    is sent as exact text (a JSON number would drop digits) and is still sorted
    and filtered as a number. Caller dicts are copied, never mutated.
    """
    columns = list(columns)
    amount_fields = []
    for index, column in enumerate(columns):
        field = column.get("field")
        values = [row[field] for row in rows if row.get(field) is not None]
        if not values or "valueFormatter" in column:
            continue
        if all(isinstance(value, bool) for value in values):
            columns[index] = {
                **column,
                "cellDataType": False,
                "valueFormatter": "value == null ? '' : value ? 'Yes' : 'No'",
                # What the column filter matches: the word on screen.
                "filterValueGetter": f"data.{field} == null ? '' "
                f": data.{field} ? 'Yes' : 'No'",
            }
        elif all(isinstance(value, Decimal) for value in values):
            amount_fields.append(field)
            columns[index] = {
                **column,
                "cellDataType": False,
                "filter": "agNumberColumnFilter",
                "filterValueGetter": f"data.{field} == null ? null "
                f": Number(data.{field})",
                ":comparator": "(a, b) => (a == null ? -Infinity : Number(a))"
                " - (b == null ? -Infinity : Number(b))",
            }
    if amount_fields:
        rows = [
            {
                **row,
                **{
                    field: format_amount(row[field])
                    for field in amount_fields
                    if row.get(field) is not None
                },
            }
            for row in rows
        ]
    return columns, rows


# The look of ``ui.link``, for a cell that opens its own page.
_LINK_CELL_CLASSES = ("nicegui-link", "cursor-pointer")


def _with_link_style(columns: list[dict], linked_fields: Collection[str]) -> list[dict]:
    """Style the cells of ``linked_fields`` that hold a value as links."""
    return [
        {**column, "cellClassRules": dict.fromkeys(_LINK_CELL_CLASSES, "!!value")}
        if column.get("field") in linked_fields
        else column
        for column in columns
    ]


# AG Grid reports a key on a focused cell but does nothing with Enter, so a grid
# that opens something on click could only be used with a mouse (#480). Clicking
# the cell keeps one path for both. Built in the browser (the ":" option key):
# NiceGUI does not send the DOM key event to Python.
_ENTER_CLICKS_CELL = (
    "p => { if (p.event.key === 'Enter' && !p.event.repeat) p.event.target.click() }"
)


def data_grid(
    column_defs: list[dict],
    row_data: list[dict],
    *,
    compact: bool = False,
    auto_height: bool = False,
    row_click_to: Callable[[dict], str] | None = None,
    link_columns: Mapping[str, Callable[[str], str]] | None = None,
    on_cell_click: Callable[[Any], Any] | None = None,
    on_row_click: Callable[[Any], Awaitable[None]] | Callable[[Any], Any] | None = None,
    default_col_def: dict | None = None,
    selection: str | None = None,
) -> ui.aggrid:
    """Render an AG Grid with the admin theme class + shared defaults.

    Width: columns are never squeezed to fit the container. A column keeps the
    ``width`` it declares, one without a ``width`` flexes with a readable
    minimum, and the grid scrolls horizontally when they do not fit.

    Height:
    - default → viewport-sized (``--admin-grid-height``); ``compact=True`` →
      the shorter ``--admin-grid-height-compact``. Both are *fixed*, so a grid
      holding fewer rows than the container leaves empty space below the last
      row.
    - ``auto_height=True`` → the height is *derived from the row count* and set
      inline, so there is no empty space under the last row. Use only when the
      caller bounds the row count; every row is laid out, so an unbounded grid
      gets an arbitrarily tall page. ``compact`` is ignored when
      ``auto_height`` is set.

      This deliberately does **not** use AG Grid's ``domLayout: "autoHeight"``.
      That was tried first and does not work in the NiceGUI embed: AG Grid grows
      its inner ``.ag-root-wrapper`` (measured 339px for 8 rows) while the outer
      NiceGUI element keeps the height Quasar computed for it (256px), so the
      grid paints 83px over whatever follows it — on the dashboard the Quick
      Actions section was overlapped and its heading hidden. Deriving a fixed
      height keeps the mechanism that already works and only changes where the
      number comes from.

    Values: booleans show as Yes / No and ``Decimal`` amounts keep every digit,
    without trailing zeros (see ``_with_typed_values``). Timestamps and counts
    are the caller's: ``format_timestamp`` and ``COUNT_FORMATTER``.

    Rows carry no selection control. Pass ``selection="single"`` (or an AG Grid
    ``rowSelection`` dict) only for a grid whose caller acts on the selection.

    Click handling (all optional, async-safe):
    - ``row_click_to``: row dict → route; navigates on cellClicked (the common
      list→detail case).
    - ``link_columns``: field → (cell value → route). Those cells look like links
      and lead to their own route instead of the row's. A cell without a value is
      not a link and behaves like the rest of the row.
    - ``on_cell_click`` / ``on_row_click``: raw handlers (sync or async) for the
      cellClicked / rowClicked events (e.g. opening a detail dialog).
    - Keyboard: with any of the above, Enter on a focused cell clicks it.

    Handlers receive ``e.args`` limited to ``_CLICK_EVENT_ARGS`` (``data``,
    ``rowIndex``, ``rowId``, ``colId``, ``value``, ``selected``) — see the note
    on that constant for why the rest of the AG Grid event is withheld.
    """
    col_def = {**_SHARED_DEFAULT_COL_DEF, **(default_col_def or {})}
    column_defs, row_data = _with_typed_values(column_defs, row_data)
    options: dict[str, Any] = {
        "columnDefs": _with_link_style(
            _sized_columns(column_defs, col_def), link_columns or {}
        ),
        "rowData": row_data,
        "rowHeight": AdminMetrics.GRID_ROW_HEIGHT,
        "defaultColDef": col_def,
    }
    if row_click_to or link_columns or on_cell_click or on_row_click:
        options[":onCellKeyDown"] = _ENTER_CLICKS_CELL
    if selection is not None:
        options["rowSelection"] = (
            {"mode": "singleRow"} if selection == "single" else selection
        )
    if auto_height:
        height_class = AdminClasses.GRID_AUTO
    else:
        height_class = AdminClasses.GRID_COMPACT if compact else AdminClasses.GRID
    # NiceGUI's default is ``autoSizeStrategy: fitGridWidth``, which shrinks every
    # column into the container (36px cells, no horizontal scroll) and is
    # incompatible with ``flex``.
    grid = ui.aggrid(options, auto_size_columns=False).classes(f"w-full {height_class}")
    if auto_height:
        # At least one row's worth so a zero-row grid is not 0px tall.
        visible_rows = max(len(row_data), 1)
        grid.style(
            f"height: {_GRID_HEADER_HEIGHT + visible_rows * AdminMetrics.GRID_ROW_HEIGHT + _GRID_BORDER_HEIGHT}px"
        )

    if row_click_to is not None or link_columns:

        def open_route(e: Any) -> None:
            cell_route = (link_columns or {}).get(e.args["colId"])
            if cell_route is not None and e.args["value"]:
                navigate_to(cell_route(e.args["value"]))
            elif row_click_to is not None:
                navigate_to(row_click_to(e.args["data"]))

        grid.on("cellClicked", open_route, args=_CLICK_EVENT_ARGS)
    elif on_cell_click is not None:
        grid.on("cellClicked", on_cell_click, args=_CLICK_EVENT_ARGS)
    if on_row_click is not None:
        grid.on("rowClicked", on_row_click, args=_CLICK_EVENT_ARGS)
    return grid


def pagination(
    *,
    current: int,
    total_pages: int,
    on_prev: Callable[..., Any],
    on_next: Callable[..., Any],
) -> ui.row:
    """Prev / page-label / next row, right-aligned, with disabled end states."""
    with ui.row().classes(
        f"items-center q-mt-md q-gutter-sm {AdminClasses.PAGINATION}"
    ) as row:
        prev_btn = ui.button("Previous", on_click=on_prev).props("flat")
        if current <= 1:
            prev_btn.props("disable")
        ui.label(f"{current} / {total_pages}")
        next_btn = ui.button("Next", on_click=on_next).props("flat")
        if current >= total_pages:
            next_btn.props("disable")
    return row
