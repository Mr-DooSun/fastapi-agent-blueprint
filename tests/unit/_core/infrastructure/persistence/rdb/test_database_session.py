import asyncio

import pytest
from structlog.testing import capture_logs

from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.persistence.rdb.exceptions import DatabaseException


@pytest.mark.asyncio
async def test_session_propagates_domain_exception(test_db):
    """Regression for #245.

    A ``BaseCustomException`` raised inside the ``session()`` block — e.g. the
    404 a repository raises on a missing row — must propagate unchanged. It must
    NOT be masked as a 500 ``DB_INTERNAL_ERROR`` by the catch-all wrapper.
    """
    with pytest.raises(BaseCustomException) as exc_info:
        async with test_db.session():
            raise BaseCustomException(
                status_code=404, message="missing", error_code="NOT_FOUND"
            )

    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == "NOT_FOUND"
    # The wrapper must not have re-typed it into a DatabaseException.
    assert not isinstance(exc_info.value, DatabaseException)


@pytest.mark.asyncio
async def test_session_wraps_unexpected_error(test_db):
    """A non-domain error inside the block is still wrapped as a 500."""
    with pytest.raises(DatabaseException) as exc_info:
        async with test_db.session():
            raise RuntimeError("boom")

    assert exc_info.value.status_code == 500
    assert exc_info.value.error_code == "DB_INTERNAL_ERROR"


def _break(monkeypatch, session, step: str) -> None:
    """Make a rollback or close do its work and then fail, like on a dead connection."""
    real = getattr(session, step)

    async def fail() -> None:
        await real()
        raise ConnectionError("dead")

    monkeypatch.setattr(session, step, fail)


@pytest.mark.asyncio
async def test_a_failing_close_raises_when_the_body_succeeded(test_db, monkeypatch):
    with capture_logs() as logs, pytest.raises(ConnectionError):
        async with test_db.session() as session:
            _break(monkeypatch, session, "close")

    assert logs == []


@pytest.mark.asyncio
async def test_an_error_the_caller_handles_does_not_hide_a_failing_close(
    test_db, monkeypatch
):
    with capture_logs() as logs, pytest.raises(ConnectionError):
        try:
            raise KeyError("of the caller")
        except KeyError:
            async with test_db.session() as session:
                _break(monkeypatch, session, "close")

    assert logs == []


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["rollback", "close"])
async def test_a_failing_clean_up_does_not_replace_the_error_of_the_body(
    test_db, monkeypatch, step
):
    with capture_logs() as logs, pytest.raises(BaseCustomException, match="missing"):
        async with test_db.session() as session:
            _break(monkeypatch, session, step)
            raise BaseCustomException(404, "missing", "NOT_FOUND")

    assert logs == [
        {
            "event": "database_clean_up_failed",
            "log_level": "warning",
            "error_type": "ConnectionError",
            "after_error_type": "BaseCustomException",
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["rollback", "close"])
async def test_a_clean_up_can_be_cancelled(test_db, monkeypatch, step):
    waiting = asyncio.Event()

    async def fail() -> None:
        async with test_db.session() as session:
            real = getattr(session, step)

            async def wait() -> None:
                await real()
                waiting.set()
                await asyncio.Event().wait()

            monkeypatch.setattr(session, step, wait)
            raise BaseCustomException(404, "missing", "NOT_FOUND")

    task = asyncio.create_task(fail())
    await asyncio.wait_for(waiting.wait(), 5)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
