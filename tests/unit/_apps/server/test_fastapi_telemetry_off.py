"""The server app must not emit FastAPI's own HTTP spans.

FastAPI 0.170 traces every request once a global TracerProvider exists and
records the query string. The project exports PydanticAI spans only, so
``create_app`` passes ``telemetry=`` with tracing, metrics and logs off.
"""

from __future__ import annotations

import pytest

pytest.importorskip("opentelemetry.sdk.trace")

from fastapi.testclient import TestClient  # noqa: E402
from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter,
)


@pytest.fixture
def exporter():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    previous = getattr(trace, "_TRACER_PROVIDER", None)
    trace._TRACER_PROVIDER_SET_ONCE._done = False
    trace.set_tracer_provider(provider)
    yield exporter
    provider.shutdown()
    trace._TRACER_PROVIDER_SET_ONCE._done = False
    trace._TRACER_PROVIDER = previous


def test_server_app_emits_no_http_spans(exporter):
    from src._apps.server.app import create_app

    app = create_app()
    with TestClient(app) as client:
        client.get("/health?token=secret")

    assert exporter.get_finished_spans() == ()
