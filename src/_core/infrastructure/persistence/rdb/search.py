"""Substring search for a term typed by a person (#480)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement
from sqlalchemy.orm import InstrumentedAttribute

from src._core.domain.validation import INVALID_SEARCH_TERM, search_term_problem
from src._core.exceptions.base_exception import BaseCustomException

# Not the backslash: in a MySQL string literal it needs escaping of its own.
_ESCAPE = "/"


def contains_ignore_case(
    column: InstrumentedAttribute[Any], term: str
) -> ColumnElement[bool]:
    """``column`` contains ``term``, ignoring case.

    Every character of ``term`` is plain text. ``%`` and ``_`` would otherwise be
    wildcards, and without an ``ESCAPE`` clause PostgreSQL and MySQL also read a
    backslash as an escape while SQLite does not.

    Raises a 400 for a term the database cannot take (``search_term_problem``).
    """
    if problem := search_term_problem(term):
        raise BaseCustomException(
            status_code=400, message=problem, error_code=INVALID_SEARCH_TERM
        )
    for special in (_ESCAPE, "%", "_"):  # the escape character first
        term = term.replace(special, _ESCAPE + special)
    return column.ilike(f"%{term}%", escape=_ESCAPE)
