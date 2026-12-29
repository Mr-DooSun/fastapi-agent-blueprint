from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pymysql.err import OperationalError as DriverOperationalError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from src._core.application.usage_tracker import track_agent_usage
from src.ai_usage.domain.services.ai_usage_service import AiUsageService
from src.ai_usage.infrastructure.database.models.ai_usage_model import AiUsageModel
from src.ai_usage.infrastructure.repositories.ai_usage_repository import (
    AiUsageRepository,
)
from tests.factories.ai_usage_factory import (
    make_agent_usage_record,
    make_create_ai_usage_request,
)


@pytest.mark.asyncio
async def test_insert_usage_once_returns_existing_for_duplicate_call_id(test_db):
    repo = AiUsageRepository(database=test_db)
    request = make_create_ai_usage_request(call_id="dup-call")

    first = await repo.insert_usage_once(entity=request)
    second = await repo.insert_usage_once(entity=request)

    assert first.id == second.id


@pytest.mark.asyncio
async def test_insert_usage_once_handles_concurrent_duplicate_call_id(test_db):
    repo = AiUsageRepository(database=test_db)
    request = make_create_ai_usage_request(call_id="race-call")

    results = await asyncio.gather(
        repo.insert_usage_once(entity=request),
        repo.insert_usage_once(entity=request),
    )

    assert results[0].id == results[1].id


@pytest.mark.asyncio
async def test_select_usage_logs_filters_and_counts(test_db):
    repo = AiUsageRepository(database=test_db)
    await repo.insert_usage_once(
        entity=make_create_ai_usage_request(
            call_id="org-1-call",
            org_id="filter-org-1",
            model="gpt-a",
        )
    )
    await repo.insert_usage_once(
        entity=make_create_ai_usage_request(
            call_id="org-2-call",
            org_id="filter-org-2",
            model="gpt-b",
        )
    )

    datas, total = await repo.select_usage_logs(
        page=1, page_size=10, org_id="filter-org-1"
    )

    assert total == 1
    assert datas[0].call_id == "org-1-call"


@pytest.mark.asyncio
async def test_select_usage_summary_and_by_org(test_db):
    repo = AiUsageRepository(database=test_db)
    now = datetime.now(UTC).replace(tzinfo=None)
    await repo.insert_usage_once(
        entity=make_create_ai_usage_request(
            call_id="summary-1",
            org_id="summary-org",
            occurred_at=now - timedelta(minutes=1),
        )
    )
    await repo.insert_usage_once(
        entity=make_create_ai_usage_request(
            call_id="summary-2",
            org_id="summary-org",
            occurred_at=now,
        )
    )

    summary = await repo.select_usage_summary(org_id="summary-org")
    by_org = await repo.select_usage_by_org(org_id="summary-org")

    assert summary.call_count == 2
    assert summary.total_tokens == 42
    assert by_org[0].org_id == "summary-org"
    assert by_org[0].total_tokens == 42


@pytest.mark.asyncio
async def test_provider_cost_snapshot_round_trips(test_db):
    repo = AiUsageRepository(database=test_db)
    request = make_create_ai_usage_request(
        call_id="cost-call",
        provider_cost_amount=Decimal("0.0000123456"),
        provider_cost_currency="usd",
        provider_cost_source="response",
    )

    created = await repo.insert_usage_once(entity=request)

    assert created.provider_cost_amount == Decimal("0.0000123456")
    assert created.provider_cost_currency == "USD"
    assert created.provider_cost_source == "response"


@pytest.mark.asyncio
async def test_nested_calls_persist_and_read_back_their_parent(test_db):
    """The whole path: tracker -> service -> request -> model -> DTO (#454)."""
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))

    def track(call_id: str):
        return track_agent_usage(
            call_id=call_id,
            agent_name="parent-linkage",
            model="gpt-test",
            recorder=service,
        )

    async with track("linkage-root"):
        async with track("linkage-child"):
            pass

    datas, _ = await service.get_usage_logs(
        page=1, page_size=10, agent_name="parent-linkage"
    )

    assert {data.call_id: data.parent_call_id for data in datas} == {
        "linkage-root": None,
        "linkage-child": "linkage-root",
    }


@pytest.mark.asyncio
async def test_cancelled_calls_are_stored_once_with_their_parent(test_db):
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))
    running = asyncio.Event()

    def track(call_id: str):
        return track_agent_usage(
            call_id=call_id, agent_name="cancelled", model="gpt-test", recorder=service
        )

    async def nested_calls() -> None:
        async with track("cancelled-root"):
            async with track("cancelled-child"):
                running.set()
                await asyncio.sleep(60)

    call = asyncio.create_task(nested_calls())
    await running.wait()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call

    datas, total = await service.get_usage_logs(
        page=1, page_size=10, agent_name="cancelled"
    )
    assert total == 2
    assert {
        data.call_id: (data.status, data.error_code, data.parent_call_id)
        for data in datas
    } == {
        "cancelled-root": ("error", "CANCELLED", None),
        "cancelled-child": ("error", "CANCELLED", "cancelled-root"),
    }


@pytest.mark.asyncio
async def test_recent_top_level_calls_skip_sub_agent_calls(test_db):
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))

    def track(call_id: str):
        return track_agent_usage(
            call_id=call_id, agent_name="recent", model="gpt-test", recorder=service
        )

    for run in ("recent-1", "recent-2", "recent-3"):
        async with track(run):
            async with track(f"{run}-child"):
                pass

    calls = await service.get_recent_top_level_calls(limit=2)

    assert [call.call_id for call in calls] == ["recent-3", "recent-2"]


@pytest.mark.asyncio
async def test_calls_of_a_request_keep_the_latest_and_count_them_all(test_db):
    """Two runs share one ID, as when a client repeats its X-Request-ID."""
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))

    def track(call_id: str, request_id: str = "tree-req"):
        return track_agent_usage(
            call_id=call_id,
            agent_name="tree",
            model="gpt-test",
            recorder=service,
            request_id=request_id,
        )

    for run in ("tree-1", "tree-2"):
        async with track(run):
            for child in ("a", "b"):
                async with track(f"{run}-{child}"):
                    pass
    async with track("tree-other", request_id="tree-req-2"):
        pass

    whole = await service.get_request_call_tree(request_id="tree-req", limit=10)
    cut = await service.get_request_call_tree(request_id="tree-req", limit=5)

    def shape(tree):
        return [(n.call.call_id, n.depth, n.parent_link) for n in tree.nodes]

    first_run = [("tree-1", 0, "ok"), ("tree-1-a", 1, "ok"), ("tree-1-b", 1, "ok")]
    second_run = [("tree-2", 0, "ok"), ("tree-2-a", 1, "ok"), ("tree-2-b", 1, "ok")]
    assert shape(whole) == first_run + second_run
    # The oldest row is cut first. Here that is a child, so no call loses its parent.
    assert shape(cut) == [first_run[0], first_run[2], *second_run]
    assert whole.total_calls == cut.total_calls == 6


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case_id, request_id",
    [
        ("nul-middle", "a\x00b"),
        ("nul-only", "\x00"),
        ("high-surrogate", "\ud800"),
        ("low-surrogate", "req\udfff"),
    ],
)
async def test_select_calls_by_request_id_returns_empty_for_unqueryable_ids(
    test_db, monkeypatch, case_id, request_id
):
    """Unqueryable IDs never query the database and return empty on every engine (#555)."""
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))
    await service.record_usage(
        make_agent_usage_record(
            call_id=f"unqueryable-{case_id}", request_id="valid-req"
        )
    )

    def _fail_session():
        raise AssertionError("database query should not run for unqueryable ID")

    monkeypatch.setattr(test_db, "session", _fail_session)

    tree = await service.get_request_call_tree(request_id=request_id, limit=10)

    assert tree.nodes == []
    assert tree.total_calls == 0


async def test_concurrent_writes_store_every_call_once(test_db):
    repo = AiUsageRepository(database=test_db)
    call_ids = [f"concurrent-{number % 40}" for number in range(50)]

    await asyncio.gather(
        *(
            repo.insert_usage_once(
                entity=make_create_ai_usage_request(
                    call_id=call_id, org_id="concurrent-org"
                )
            )
            for call_id in call_ids
        )
    )

    datas, total = await repo.select_usage_logs(
        page=1, page_size=100, org_id="concurrent-org"
    )
    assert total == 40
    assert {data.call_id for data in datas} == set(call_ids)


async def test_a_stalled_insert_does_not_hold_up_another_call(test_db):
    """The stalled one waits for a transaction that holds the same ``call_id`` (#508)."""
    if test_db.async_engine.dialect.name == "sqlite":
        pytest.skip("SQLite takes one writer at a time")
    repo = AiUsageRepository(database=test_db)
    request = make_create_ai_usage_request(call_id="stalled")

    async with test_db.async_session_factory() as blocker:
        blocker.add(AiUsageModel(**request.model_dump(exclude_none=True)))
        await blocker.flush()
        stalled = asyncio.create_task(repo.insert_usage_once(entity=request))
        await asyncio.sleep(0.2)
        assert not stalled.done()

        unrelated = await asyncio.wait_for(
            repo.insert_usage_once(
                entity=make_create_ai_usage_request(call_id="unrelated")
            ),
            timeout=5,
        )
        assert unrelated.call_id == "unrelated"

        await blocker.rollback()
    assert (await asyncio.wait_for(stalled, 5)).call_id == "stalled"


async def test_writers_of_one_call_survive_a_deadlock(test_db):
    """MySQL ends all but one of them with error 1213 when the blocker rolls back (#557)."""
    if test_db.async_engine.dialect.name == "sqlite":
        pytest.skip("SQLite takes one writer at a time")
    service = AiUsageService(ai_usage_repository=AiUsageRepository(database=test_db))

    async def write() -> None:
        async with track_agent_usage(
            call_id="deadlock",
            agent_name="deadlock",
            model="gpt-test",
            recorder=service,
        ):
            pass

    with capture_logs() as logs:
        async with test_db.async_session_factory() as blocker:
            blocker.add(
                AiUsageModel(
                    **make_create_ai_usage_request(call_id="deadlock").model_dump(
                        exclude_none=True
                    )
                )
            )
            await blocker.flush()
            writers = [asyncio.create_task(write()) for _ in range(4)]
            await asyncio.sleep(0.2)
            assert not any(writer.done() for writer in writers)
            await blocker.rollback()
        await asyncio.wait_for(asyncio.gather(*writers), 5)

    assert "agent_usage_record_failed" not in [log["event"] for log in logs]
    _, total = await service.get_usage_logs(page=1, page_size=10, agent_name="deadlock")
    assert total == 1


def _fail_commits(monkeypatch, *, code: int, times: int) -> list[AsyncSession]:
    """Let the first ``times`` commits fail as MySQL does. Returns the sessions used."""
    commit = AsyncSession.commit
    sessions: list[AsyncSession] = []

    async def failing_commit(session: AsyncSession) -> None:
        sessions.append(session)
        if len(sessions) <= times:
            raise OperationalError(
                "INSERT", {}, DriverOperationalError(code, "simulated")
            )
        await commit(session)

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    return sessions


async def test_insert_after_a_deadlock_uses_a_new_session(test_db, monkeypatch):
    repo = AiUsageRepository(database=test_db)
    sessions = _fail_commits(monkeypatch, code=1213, times=2)

    stored = await repo.insert_usage_once(
        entity=make_create_ai_usage_request(call_id="retried", org_id="retry-org")
    )

    assert stored.call_id == "retried"
    assert len({id(session) for session in sessions}) == 3
    _, total = await repo.select_usage_logs(page=1, page_size=10, org_id="retry-org")
    assert total == 1


async def test_insert_after_a_deadlock_returns_the_row_of_another_writer(
    test_db, monkeypatch
):
    repo = AiUsageRepository(database=test_db)
    request = make_create_ai_usage_request(call_id="other-writer")
    first = await repo.insert_usage_once(entity=request)
    _fail_commits(monkeypatch, code=1213, times=1)

    assert (await repo.insert_usage_once(entity=request)).id == first.id


@pytest.mark.parametrize(("code", "attempts"), [(1213, 3), (1205, 1)])
async def test_insert_raises_a_lasting_deadlock_and_any_other_error(
    test_db, monkeypatch, code, attempts
):
    """1205 is a lock wait timeout: it has waited long enough already."""
    repo = AiUsageRepository(database=test_db)
    sessions = _fail_commits(monkeypatch, code=code, times=100)

    with pytest.raises(OperationalError):
        await repo.insert_usage_once(
            entity=make_create_ai_usage_request(call_id=f"failing-{code}")
        )

    assert len(sessions) == attempts
