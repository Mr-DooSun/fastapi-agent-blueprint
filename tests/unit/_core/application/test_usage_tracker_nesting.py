"""Parent linkage of nested agent calls (#454, ADR 067 Decision 2).

No test passes a parent explicitly: the link must come from the context alone,
because existing call sites do not change.
"""

from __future__ import annotations

import asyncio

import pytest

from src._core.application.usage_tracker import track_agent_usage
from src._core.domain.value_objects.agent_usage_record import AgentUsageRecord


class _Recorder:
    def __init__(self) -> None:
        self.parents: dict[str, str | None] = {}

    async def record_usage(self, record: AgentUsageRecord) -> AgentUsageRecord:
        self.parents[record.call_id] = record.parent_call_id
        return record


def _track(call_id: str, recorder: _Recorder):
    return track_agent_usage(
        call_id=call_id, agent_name="agent", model="gpt-test", recorder=recorder
    )


async def test_top_level_calls_have_no_parent() -> None:
    recorder = _Recorder()

    async with _track("first", recorder):
        pass
    async with _track("second", recorder):
        pass

    assert recorder.parents == {"first": None, "second": None}


async def test_nested_calls_record_the_nearest_enclosing_call() -> None:
    recorder = _Recorder()

    async with _track("root", recorder):
        async with _track("child", recorder):
            async with _track("grandchild", recorder):
                pass
        async with _track("second-child", recorder):
            pass

    assert recorder.parents == {
        "root": None,
        "child": "root",
        "grandchild": "child",
        "second-child": "root",
    }


async def test_gathered_siblings_share_the_parent_and_never_parent_each_other() -> None:
    recorder = _Recorder()
    all_siblings_open = asyncio.Barrier(3)

    async def sibling(name: str) -> None:
        async with _track(name, recorder):
            # Every sibling is open at once here, so a context shared between
            # them would hand one sibling's id to another's nested call.
            await all_siblings_open.wait()
            async with _track(f"{name}-nested", recorder):
                await asyncio.sleep(0)

    async with _track("root", recorder):
        await asyncio.gather(sibling("a"), sibling("b"), sibling("c"))
        async with _track("after-gather", recorder):
            pass

    assert recorder.parents == {
        "root": None,
        "a": "root",
        "b": "root",
        "c": "root",
        "a-nested": "a",
        "b-nested": "b",
        "c-nested": "c",
        "after-gather": "root",
    }


async def test_gathered_top_level_calls_stay_parentless() -> None:
    recorder = _Recorder()
    both_open = asyncio.Barrier(2)

    async def call(name: str) -> None:
        async with _track(name, recorder):
            await both_open.wait()

    await asyncio.gather(call("a"), call("b"))

    assert recorder.parents == {"a": None, "b": None}


async def test_context_is_restored_when_a_nested_call_raises() -> None:
    recorder = _Recorder()

    async with _track("root", recorder):
        with pytest.raises(ValueError, match="agent failed"):
            async with _track("failing", recorder):
                raise ValueError("agent failed")
        async with _track("after-failure", recorder):
            pass
    async with _track("next-root", recorder):
        pass

    assert recorder.parents == {
        "root": None,
        "failing": "root",
        "after-failure": "root",
        "next-root": None,
    }


async def test_context_is_restored_when_recording_fails() -> None:
    recorder = _Recorder()

    async def failing_recorder(record: AgentUsageRecord) -> AgentUsageRecord:
        raise RuntimeError("record failed")

    with pytest.raises(RuntimeError, match="record failed"):
        async with track_agent_usage(
            call_id="unrecorded",
            agent_name="agent",
            model="gpt-test",
            recorder=failing_recorder,
        ):
            pass
    async with _track("next-root", recorder):
        pass

    assert recorder.parents == {"next-root": None}


async def test_context_is_restored_when_a_nested_call_is_cancelled() -> None:
    recorder = _Recorder()

    async with _track("root", recorder):
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0):
                async with _track("cancelled", recorder):
                    await asyncio.sleep(60)
        async with _track("after-cancel", recorder):
            pass

    # A cancelled call writes no ledger row (unchanged behaviour); only the
    # context matters here.
    assert recorder.parents == {"root": None, "after-cancel": "root"}


async def test_closing_in_another_task_neither_raises_nor_leaks() -> None:
    """A streamed call can be entered in one task and closed in another."""
    recorder = _Recorder()
    streamed = _track("streamed", recorder)

    async def close_then_call() -> None:
        await streamed.__aexit__(None, None, None)
        async with _track("after-close", recorder):
            pass

    await streamed.__aenter__()
    # The new task starts from a copy of this context, with "streamed" current.
    await asyncio.create_task(close_then_call())

    assert recorder.parents == {"streamed": None, "after-close": None}
