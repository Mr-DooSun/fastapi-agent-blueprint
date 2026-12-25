"""Container + content builders for the admin design system (#193 follow-up).

``card`` / ``section`` are context managers (they hold children); ``stat_card``
and ``field_row`` are leaf builders that return the element.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from nicegui import ui

from src._core.infrastructure.admin.navigation import link, navigate_to
from src._core.infrastructure.admin.theme import AdminClasses


@contextmanager
def card(*, clickable_to: str | None = None, classes: str = "") -> Iterator[ui.card]:
    """A themed card container. ``clickable_to`` makes the whole card navigate."""
    element = ui.card().classes(classes)
    if clickable_to is not None:
        element.classes("cursor-pointer").on("click", lambda: navigate_to(clickable_to))
    with element:
        yield element


@contextmanager
def section(title: str | None = None, *, classes: str = "") -> Iterator[ui.column]:
    """A vertical content section with an optional heading."""
    with ui.column().classes(f"w-full q-gutter-sm {classes}".strip()) as column:
        if title:
            ui.label(title).classes("text-subtitle1 text-weight-bold")
        yield column


def stat_card(label: str, value: str | int, *, icon: str | None = None) -> ui.card:
    """A metric tile: caption label + large value (replaces ai_usage tiles).

    Carries a minimum width because a card sizes to its own content: without it a
    row of tiles came out ragged — 88px / 64px / 62px for "AI Usage" / "Docs" /
    "User" — which reads as three unrelated boxes instead of one row of metrics.
    """
    with ui.card().classes(f"q-pa-md {AdminClasses.STAT_CARD}") as element:
        if icon is not None:
            ui.icon(icon).classes("text-h5 text-primary")
        ui.label(str(label)).classes(f"text-caption {AdminClasses.MUTED}")
        ui.label(str(value)).classes("text-h6")
    return element


def field_row(
    label: str, value: str, *, is_empty: bool = False, link_to: str | None = None
) -> ui.row:
    """One label/value detail row. ``value`` is pre-formatted by the caller.

    The value may break anywhere: an unbroken string (a URL) would otherwise set
    the row's minimum width and push the page past the viewport. ``link_to`` makes
    the value a link to another page.
    """
    with ui.row().classes("items-center q-py-xs") as row:
        ui.label(label).classes(AdminClasses.FIELD_LABEL)
        value_label = link(value, link_to) if link_to else ui.label(value)
        value_label.classes("wrap-anywhere")
        if is_empty:
            value_label.classes(AdminClasses.EMPTY_VALUE)
    return row
