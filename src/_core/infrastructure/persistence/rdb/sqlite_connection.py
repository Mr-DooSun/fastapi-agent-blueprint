"""SQLite connection hardening: release closed cursor locks (#509) and handle non-UTF-8 TEXT (#556)."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import weakref
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import structlog

_logger = structlog.stdlib.get_logger(__name__)

_TABLE_NAME_RE = re.compile(
    r"""^\s*(?:"""
    r"""(?:INSERT(?:\s+OR\s+[A-Z]+)?|REPLACE)\s+INTO\s+([`"\[]?[A-Za-z_][A-Za-z0-9_$.]*[`"\]]?)"""
    r"""|UPDATE(?:\s+OR\s+[A-Z]+)?\s+([`"\[]?[A-Za-z_][A-Za-z0-9_$.]*[`"\]]?)"""
    r"""|.*?FROM\s+([`"\[]?[A-Za-z_][A-Za-z0-9_$.]*[`"\]]?)"""
    r""")""",
    re.IGNORECASE | re.DOTALL,
)
_WRITE_STMT_RE = re.compile(r"^\s*(?:INSERT|UPDATE|REPLACE)\b", re.IGNORECASE)
_WHERE_BOUNDARY_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_NAMED_PARAM_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


class MalformedSqliteTextWriteError(ValueError):
    """Raised when caller writes a flagged non-UTF-8 placeholder back to SQLite."""


class MalformedSqliteText(str):
    """Visible ``str`` marker preserving raw bytes for non-UTF-8 SQLite TEXT (#556).

    SQLite ``TEXT`` columns can contain arbitrary non-UTF-8 bytes stored by external
    tools or older versions. Returning ``MalformedSqliteText`` keeps queries and
    other rows readable while visibly flagging corruption rather than silently
    turning bad bytes into normal-looking U+FFFD text.
    """

    raw_bytes: bytes

    def __new__(cls, raw_bytes: bytes) -> MalformedSqliteText:
        label = f"[malformed UTF-8 ({len(raw_bytes)}B)]"
        instance = super().__new__(cls, label)
        instance.raw_bytes = raw_bytes
        return instance


def _decode_sqlite_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return MalformedSqliteText(raw)


def _strip_sql_quotes(identifier: str) -> str:
    return identifier.strip().strip('"`[]')


def _extract_table_name(sql: str) -> str | None:
    match = _TABLE_NAME_RE.match(sql)
    if not match:
        return None
    for group in match.groups():
        if group:
            return _strip_sql_quotes(group)
    return None


def _write_clause_prefix(sql: str) -> str:
    if not _WRITE_STMT_RE.match(sql):
        return ""
    if sql.lstrip().upper().startswith("UPDATE"):
        where_match = _WHERE_BOUNDARY_RE.search(sql)
        if where_match:
            return sql[: where_match.start()]
    return sql


def _iter_written_values(sql: str, parameters: Any) -> Iterable[Any]:
    prefix = _write_clause_prefix(sql)
    if not prefix or not parameters:
        return ()
    if isinstance(parameters, Mapping):
        written_names = set(_NAMED_PARAM_RE.findall(prefix))
        return [parameters[name] for name in written_names if name in parameters]
    if isinstance(parameters, Sequence) and not isinstance(
        parameters, (str, bytes, bytearray)
    ):
        qmark_count = prefix.count("?")
        if qmark_count:
            return parameters[:qmark_count]
    return ()


def _reject_malformed_write_back(sql: str, parameters: Any) -> None:
    for value in _iter_written_values(sql, parameters):
        if isinstance(value, MalformedSqliteText):
            raise MalformedSqliteTextWriteError(
                "Refusing to write malformed UTF-8 placeholder back to SQLite; "
                "repair the field with valid text first."
            )


class _TrackingCursor(sqlite3.Cursor):
    """Cursor that logs table/column on non-UTF-8 reads and blocks accidental write-back."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self._last_sql = ""
        self._warned_cols: set[int] = set()

    def execute(self, sql: str, parameters: Any = (), /) -> _TrackingCursor:
        _reject_malformed_write_back(sql, parameters)
        self._last_sql = sql
        self._warned_cols.clear()
        return super().execute(sql, parameters)

    def executemany(
        self, sql: str, seq_of_parameters: Iterable[Any], /
    ) -> _TrackingCursor:
        if _WRITE_STMT_RE.match(sql):
            buffered = list(seq_of_parameters)
            for params in buffered:
                _reject_malformed_write_back(sql, params)
            seq_of_parameters = buffered
        self._last_sql = sql
        self._warned_cols.clear()
        return super().executemany(sql, seq_of_parameters)

    def _warn_on_row(self, row: Any) -> None:
        if row is None:
            return
        description = self.description
        table: str | None = None
        for idx, value in enumerate(row):
            if isinstance(value, MalformedSqliteText) and idx not in self._warned_cols:
                self._warned_cols.add(idx)
                if table is None:
                    table = _extract_table_name(self._last_sql)
                column = (
                    description[idx][0]
                    if description and idx < len(description)
                    else None
                )
                _logger.warning(
                    "sqlite_non_utf8_text_read",
                    table=table,
                    column=column,
                    byte_length=len(value.raw_bytes),
                )

    def fetchone(self) -> Any:
        row = super().fetchone()
        self._warn_on_row(row)
        return row

    def fetchmany(self, size: int | None = 1) -> list[Any]:
        rows = super().fetchmany(self.arraysize if size is None else size)
        for row in rows:
            self._warn_on_row(row)
        return rows

    def fetchall(self) -> list[Any]:
        rows = super().fetchall()
        for row in rows:
            self._warn_on_row(row)
        return rows

    def __next__(self) -> Any:
        row = super().__next__()
        self._warn_on_row(row)
        return row


class LockReleasingConnection(sqlite3.Connection):
    """A connection whose ``close()`` always releases the database file (#509).

    SQLite keeps a closed connection's locks for as long as one of its statements
    is open. A write cancelled during ``INSERT ... RETURNING`` leaves such a
    statement: SQLAlchemy closes the connection, but nothing closes the cursor.
    Every later write then failed until the garbage collector found it.

    A rollback alone is not enough. It ends the write lock, and the open cursor
    still holds a read lock that blocks the next commit.

    The connection also installs a fallback ``text_factory`` once in ``__init__``
    so raw non-UTF-8 SQLite ``TEXT`` cells surface as visibly flagged markers
    rather than aborting the whole query (#556).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cursors: weakref.WeakSet[sqlite3.Cursor] = weakref.WeakSet()
        self.text_factory = _decode_sqlite_text

    # SQLAlchemy opens every statement through here. ``execute()`` on the connection
    # itself does not call it, so we route direct connection executes through a
    # tracked cursor below as well.
    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        if not args and "factory" not in kwargs:
            cur = super().cursor(_TrackingCursor)
        else:
            cur = super().cursor(*args, **kwargs)
        self._cursors.add(cur)
        return cur

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        return self.cursor().execute(sql, parameters)

    def executemany(
        self, sql: str, seq_of_parameters: Iterable[Any], /
    ) -> sqlite3.Cursor:
        return self.cursor().executemany(sql, seq_of_parameters)

    def close(self) -> None:
        # Nothing here may keep the connection from being closed.
        for cur in list(self._cursors):
            with contextlib.suppress(sqlite3.Error):
                cur.close()
        with contextlib.suppress(sqlite3.Error):
            self.rollback()
        super().close()
