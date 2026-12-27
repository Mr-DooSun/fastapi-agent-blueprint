"""The guarded entry point into OpenTelemetry setup, shared by every process.

Separate from ``otel_setup`` on purpose. ``otel_setup`` imports the
``opentelemetry`` packages at module top, so it is the thing being guarded and
cannot host its own guard — importing this module must stay cheap and safe when
the ``otel`` extra is not installed.

Server and worker bootstrap each carried a byte-for-byte copy of this function,
differing only in whether the docstring said "server" or "worker" (#331).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from starlette.applications import Starlette

    from src._core.config import Settings

_logger = structlog.stdlib.get_logger(__name__)

_configured = False


def maybe_configure_otel(settings: Settings, service_name: str) -> None:
    """Configure OpenTelemetry tracing if enabled and the otel extra is installed.

    If the extra is missing the process still boots; the skip is recorded as a
    structured log line so operators can diagnose without re-reading the README.

    ``settings`` is a parameter rather than a module-level import because the two
    call sites read it from their own app module's scope.
    """
    global _configured
    if not settings.otel_enabled:
        return
    try:
        from src._core.infrastructure.observability.otel_setup import configure_otel
    except ModuleNotFoundError as exc:
        if exc.name and not exc.name.startswith("opentelemetry"):
            raise
        _logger.warning(
            "otel_extra_not_installed",
            install_hint="uv sync --extra otel",
        )
        return
    configure_otel(settings, service_name=service_name)
    _configured = True


async def shutdown_otel() -> None:
    """Send the last spans before the process stops. Every process calls this.

    An ``atexit`` hook is not enough: uvicorn ends by raising the signal it received
    again, and a process that dies of a signal runs no exit hooks (#507).
    """
    if not _configured:
        return
    from src._core.infrastructure.observability.otel_setup import shutdown_tracing

    await asyncio.to_thread(shutdown_tracing)


def shutdown_otel_with(app: Starlette) -> None:
    """Call ``shutdown_otel`` when an ASGI application stops.

    This wraps the lifespan that is already there. Passing ``lifespan=`` instead
    would switch off ``on_event`` handlers and replace the MCP SDK's own lifespan.
    """
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(running: Any) -> AsyncIterator[Any]:
        try:
            async with inner(running) as state:
                yield state
        finally:
            await shutdown_otel()

    app.router.lifespan_context = lifespan
