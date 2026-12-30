"""SQLite connection hardening: release closed cursor locks (#509) and handle non-UTF-8 TEXT (#556)."""

from __future__ import annotations

import contextlib
import sqlite3
import weakref
from typing import Any

import structlog

_logger = structlog.stdlib.get_logger(__name__)


class MalformedSqliteTextWriteError(ValueError):
    """Raised when caller binds a flagged non-UTF-8 placeholder into SQLite."""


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


def _refuse_malformed(value: MalformedSqliteText) -> str:
    raise MalformedSqliteTextWriteError(
        "Refusing to bind a malformed UTF-8 placeholder; repair the field first."
    )


sqlite3.register_adapter(MalformedSqliteText, _refuse_malformed)


def _decode_sqlite_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return MalformedSqliteText(raw)


class _TrackingCursor(sqlite3.Cursor):
    """Cursor that logs affected column metadata on non-UTF-8 reads."""

    def _warn_on_row(self, row: Any) -> None:
        if row is None:
            return
        description = self.description
        for idx, value in enumerate(row):
            if isinstance(value, MalformedSqliteText):
                column = (
                    description[idx][0]
                    if description and idx < len(description)
                    else None
                )
                _logger.warning(
                    "sqlite_non_utf8_text_read",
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

    # SQLAlchemy opens every statement through here.
    def cursor(self, *args: Any, **kwargs: Any) -> Any:
        if not args and "factory" not in kwargs:
            cur = super().cursor(_TrackingCursor)
        else:
            cur = super().cursor(*args, **kwargs)
        self._cursors.add(cur)
        return cur

    def close(self) -> None:
        # Nothing here may keep the connection from being closed.
        for cur in list(self._cursors):
            with contextlib.suppress(sqlite3.Error):
                cur.close()
        with contextlib.suppress(sqlite3.Error):
            self.rollback()
        super().close()
