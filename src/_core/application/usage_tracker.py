from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import structlog

from src._core.domain.protocols.agent_usage_recorder_protocol import (
    AgentUsageRecorderProtocol,
)
from src._core.domain.value_objects.agent_usage_record import (
    AgentUsageRecord,
    ProviderCostSource,
    UsageStatus,
)
from src._core.domain.value_objects.prompt_snapshot import PromptSnapshot

_logger = structlog.stdlib.get_logger("src._core.application.usage_tracker")


RecorderCallable = Callable[[AgentUsageRecord], Awaitable[AgentUsageRecord]]

_CANCELLED_ERROR_CODE = "CANCELLED"
# How long a cancelled call may hold its caller while its row is written. The
# write goes on in the background after that.
_MAX_WAIT_AFTER_CANCEL_SECONDS = 2.0
# How long any write may take, counted from its start. Without a limit, a ledger that
# does not answer would hold a finished call forever, and would keep one task and its
# whole agent result for every cancelled one.
_MAX_WRITE_SECONDS = 30.0

# The event loop refers to tasks only weakly, and nothing else holds a write whose
# caller has gone.
_writes: set[asyncio.Task[None]] = set()


class UsageRecordUnconfirmedError(TimeoutError):
    """A write took too long and was stopped, so its row may or may not be stored."""


class _CallFrame:
    """One tracked call in the chain of calls enclosing the current code."""

    __slots__ = ("call_id", "closed", "parent")

    def __init__(self, call_id: str, parent: _CallFrame | None) -> None:
        self.call_id = call_id
        self.parent = parent
        self.closed = False


# asyncio copies the context into every task, which keeps siblings under
# ``asyncio.gather`` from seeing each other. The copies share the frame objects,
# so closing a call is visible in every context that inherited it. That is why
# the variable is never reset: a stream may be closed in another task, or out of
# order, where a reset could not reach the context that opened it.
_latest_frame: ContextVar[_CallFrame | None] = ContextVar(
    "agent_usage_latest_frame", default=None
)


def _open_frame() -> _CallFrame | None:
    """The nearest enclosing call that has not ended."""
    frame = _latest_frame.get()
    while frame is not None and frame.closed:
        frame = frame.parent
    return frame


class AgentUsageCapture:
    def __init__(
        self,
        *,
        call_id: str,
        agent_name: str,
        model: str,
        recorder: AgentUsageRecorderProtocol | RecorderCallable,
        parent_call_id: str | None = None,
        request_id: str | None = None,
        org_id: str | None = None,
        provider: str | None = None,
        prompt_snapshot: PromptSnapshot | None = None,
        trace_id: str | None = None,
        span_id: str | None = None,
        strict_record: bool = True,
    ) -> None:
        self.call_id = call_id
        self.parent_call_id = parent_call_id
        self.agent_name = agent_name
        self.model = model
        self.recorder = recorder
        self.request_id = request_id or _default_request_id()
        self.org_id = org_id
        self.provider = provider
        self.prompt_snapshot = prompt_snapshot
        self.trace_id = trace_id
        self.span_id = span_id
        self.strict_record = strict_record
        self.result: Any | None = None
        self.provider_cost_amount: Decimal | None = None
        self.provider_cost_currency: str | None = None
        self.provider_cost_source: ProviderCostSource | None = None
        self._started_at = datetime.now(UTC).replace(tzinfo=None)
        self._started_perf = time.perf_counter()

    def set_result(self, result: Any) -> None:
        self.result = result

    def set_provider_cost(
        self,
        *,
        amount: Decimal,
        currency: str,
        source: ProviderCostSource = "manual",
    ) -> None:
        self.provider_cost_amount = amount
        self.provider_cost_currency = currency.upper()
        self.provider_cost_source = source

    async def record(
        self,
        *,
        status: UsageStatus,
        error_code: str | None = None,
        guardrail_triggered: bool = False,
    ) -> None:
        usage_values = _extract_usage_values(self.result)
        duration_ms = round((time.perf_counter() - self._started_perf) * 1000)
        prompt = self.prompt_snapshot
        record = AgentUsageRecord(
            call_id=self.call_id,
            parent_call_id=self.parent_call_id,
            request_id=self.request_id,
            org_id=self.org_id,
            agent_name=self.agent_name,
            provider=self.provider,
            model=self.model,
            status=status,
            occurred_at=self._started_at,
            duration_ms=duration_ms,
            input_tokens=usage_values["input_tokens"],
            output_tokens=usage_values["output_tokens"],
            cache_read_tokens=usage_values["cache_read_tokens"],
            cache_write_tokens=usage_values["cache_write_tokens"],
            reasoning_tokens=usage_values["reasoning_tokens"],
            requests=usage_values["requests"],
            provider_cost_amount=self.provider_cost_amount,
            provider_cost_currency=self.provider_cost_currency,
            provider_cost_source=self.provider_cost_source,
            prompt_name=prompt.name if prompt else None,
            prompt_version=prompt.version if prompt else None,
            prompt_source=prompt.source if prompt else None,
            external_prompt_ref=prompt.external_ref if prompt else None,
            trace_id=self.trace_id,
            span_id=self.span_id,
            error_code=error_code,
            guardrail_triggered=guardrail_triggered,
            usage_metadata=usage_values["usage_metadata"],
        )
        await _record_usage(self.recorder, record)


@asynccontextmanager
async def track_agent_usage(
    *,
    call_id: str,
    agent_name: str,
    model: str,
    recorder: AgentUsageRecorderProtocol | RecorderCallable,
    request_id: str | None = None,
    org_id: str | None = None,
    provider: str | None = None,
    prompt_snapshot: PromptSnapshot | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    strict_record: bool = True,
):
    """Track one agent call and record append-only raw usage facts.

    The caller must call ``capture.set_result(result)`` after a successful
    agent run so token usage can be extracted without importing provider SDKs.

    A call started inside this block records this call as its
    ``parent_call_id`` with no change at its call site. The link is in-process
    only: it does not cross a message broker.

    Only a call that is still open can be a parent. A call that a background
    task starts after this block has ended records the nearest enclosing call
    that is still open, or no parent. A generator that holds this block open
    across ``yield`` is also the parent of calls its consumer makes until the
    generator is closed, so close a stream (``aclose()``) before making
    unrelated calls.

    A cancelled call is recorded as ``error`` with the code ``CANCELLED``, with
    the token usage if ``set_result`` was already called, and the cancellation
    then continues. The caller can be held for up to 2 seconds per nesting level
    while the row is written. A stream that its consumer closes early writes no
    row.

    A write is stopped after 30 seconds. With ``strict_record`` a finished call then
    raises ``UsageRecordUnconfirmedError``, a ``TimeoutError``.
    """

    parent = _open_frame()
    frame = _CallFrame(call_id, parent)
    capture = AgentUsageCapture(
        call_id=call_id,
        parent_call_id=parent.call_id if parent else None,
        agent_name=agent_name,
        model=model,
        recorder=recorder,
        request_id=request_id,
        org_id=org_id,
        provider=provider,
        prompt_snapshot=prompt_snapshot,
        trace_id=trace_id,
        span_id=span_id,
        strict_record=strict_record,
    )
    _latest_frame.set(frame)
    try:
        yield capture
    except asyncio.CancelledError:
        record = _start_record(
            capture, status="error", error_code=_CANCELLED_ERROR_CODE
        )
        await _wait_after_cancel(record, capture, outcome="agent_cancelled")
        raise
    except Exception as exc:
        try:
            # Prefer the exception's own stable ``error_code`` (e.g.
            # ``PROMPT_INJECTION_DETECTED``) over the class name, but sanitize it
            # so a non-custom exception with a long/non-string ``error_code``
            # can never break the ``AgentUsageRecord`` (max_length=50) and drop
            # the row. ``is_guardrail_block`` is a duck-typed marker on the
            # guardrail exceptions (#197 Phase 5) so this layer never imports
            # them (usage-tracker architecture test); ``is True`` keeps an
            # unrelated truthy attribute from flipping the flag.
            await _record(
                capture,
                status=_status_from_exception(exc),
                error_code=_safe_error_code(exc),
                guardrail_triggered=getattr(exc, "is_guardrail_block", False) is True,
            )
        except Exception as error:
            _log_failure(capture, error, outcome="agent_error")
        raise
    else:
        try:
            await _record(capture, status="ok")
        except Exception as error:
            if strict_record:
                raise
            _log_failure(capture, error, outcome="agent_success")
    finally:
        frame.closed = True


def _start_record(
    capture: AgentUsageCapture,
    *,
    status: UsageStatus,
    error_code: str | None = None,
    guardrail_triggered: bool = False,
) -> asyncio.Task[None]:
    """Write the row in a task of its own, out of reach of the caller's
    cancellation."""

    async def write() -> None:
        limit = asyncio.timeout(_MAX_WRITE_SECONDS)
        try:
            async with limit:
                await capture.record(
                    status=status,
                    error_code=error_code,
                    guardrail_triggered=guardrail_triggered,
                )
        except TimeoutError as error:
            if limit.expired():
                raise UsageRecordUnconfirmedError(
                    f"no answer from the usage ledger within {_MAX_WRITE_SECONDS:g} s"
                ) from error
            raise

    record = asyncio.create_task(write())
    _writes.add(record)
    record.add_done_callback(_writes.discard)
    return record


def _log_failure(
    capture: AgentUsageCapture, error: BaseException | None, *, outcome: str
) -> None:
    _logger.error(
        # Stopped during the commit, the row can be stored all the same.
        "agent_usage_record_unconfirmed"
        if isinstance(error, UsageRecordUnconfirmedError)
        else "agent_usage_record_failed",
        call_id=capture.call_id,
        agent_name=capture.agent_name,
        status=outcome,
        exc_info=error,
    )


async def _record(
    capture: AgentUsageCapture,
    *,
    status: UsageStatus,
    error_code: str | None = None,
    guardrail_triggered: bool = False,
) -> None:
    """Write the row of a call that has ended.

    A cancellation that arrives during the write does not change how the call
    ended, so the row being written is finished, not dropped or replaced.
    """
    record = _start_record(
        capture,
        status=status,
        error_code=error_code,
        guardrail_triggered=guardrail_triggered,
    )
    try:
        await asyncio.shield(record)
    except asyncio.CancelledError:
        outcome = "agent_success" if status == "ok" else "agent_error"
        await _wait_after_cancel(record, capture, outcome=outcome)
        raise


async def _wait_after_cancel(
    record: asyncio.Task[None], capture: AgentUsageCapture, *, outcome: str
) -> None:
    """Give the row a moment to be written before the cancellation goes on.

    Being cancelled again ends the wait at once, but not the write, which has a time
    limit of its own.
    """

    def log_failure(done: asyncio.Task[None]) -> None:
        error = None if done.cancelled() else done.exception()
        if done.cancelled() or error is not None:
            _log_failure(capture, error, outcome=outcome)

    record.add_done_callback(log_failure)
    await asyncio.wait({record}, timeout=_MAX_WAIT_AFTER_CANCEL_SECONDS)


async def _record_usage(
    recorder: AgentUsageRecorderProtocol | RecorderCallable,
    record: AgentUsageRecord,
) -> AgentUsageRecord:
    if callable(recorder):
        return await recorder(record)
    return await recorder.record_usage(record)


def _default_request_id() -> str | None:
    context = structlog.contextvars.get_contextvars()
    for key in ("request_id", "correlation_id", "taskiq_task_id"):
        value = context.get(key)
        if value:
            return str(value)
    return None


def _safe_error_code(exc: Exception) -> str:
    """A ledger-safe error code: the exception's own ``error_code`` when it is a
    short string, else the class name. Bounded to 50 chars to match the
    ``AgentUsageRecord.error_code`` constraint so recording never fails on it.
    """
    code = getattr(exc, "error_code", None)
    if isinstance(code, str) and code:
        return code[:50]
    return type(exc).__name__[:50]


def _status_from_exception(exc: Exception) -> UsageStatus:
    type_name = type(exc).__name__.lower()
    message = str(exc).lower()
    if "timeout" in type_name or "timeout" in message:
        return "timeout"
    if "ratelimit" in type_name or ("rate" in message and "limit" in message):
        return "rate_limited"
    return "error"


def _extract_usage_values(result: Any | None) -> dict[str, Any]:
    usage = _get_usage(result)
    if usage is None:
        return {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "reasoning_tokens": 0,
            "requests": 0,
            "usage_metadata": {},
        }

    usage_metadata = _usage_to_metadata(usage)
    details = usage_metadata.get("details")
    if not isinstance(details, dict):
        details = {}

    input_tokens = _int_attr(usage, "input_tokens", "request_tokens", "prompt_tokens")
    output_tokens = _int_attr(
        usage, "output_tokens", "response_tokens", "completion_tokens"
    )
    cache_read_tokens = _int_attr(usage, "cache_read_tokens") or _int_from_dict(
        details, "cache_read_tokens", "cached_tokens"
    )
    cache_write_tokens = _int_attr(usage, "cache_write_tokens") or _int_from_dict(
        details, "cache_write_tokens", "cache_creation_input_tokens"
    )
    reasoning_tokens = _int_attr(usage, "reasoning_tokens") or _int_from_dict(
        details, "reasoning_tokens"
    )

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
        "reasoning_tokens": reasoning_tokens,
        "requests": _int_attr(usage, "requests") or 1,
        "usage_metadata": usage_metadata,
    }


def _get_usage(result: Any | None) -> Any | None:
    if result is None:
        return None
    usage = getattr(result, "usage", None)
    if callable(usage):
        return usage()
    return usage


def _usage_to_metadata(usage: Any) -> dict[str, Any]:
    if hasattr(usage, "model_dump"):
        data = usage.model_dump()
        return data if isinstance(data, dict) else {}
    if hasattr(usage, "__dict__"):
        # pydantic-ai keeps the text of a deprecation warning in a private field.
        return {k: v for k, v in usage.__dict__.items() if not k.startswith("_")}
    return {}


def _int_attr(obj: Any, *names: str) -> int:
    for name in names:
        value = getattr(obj, name, None)
        if isinstance(value, int):
            return max(value, 0)
    return 0


def _int_from_dict(data: dict[str, Any], *names: str) -> int:
    for name in names:
        value = data.get(name)
        if isinstance(value, int):
            return max(value, 0)
    return 0
