from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src._apps.server.app import app as default_app
from src._apps.server.di.container import create_server_container
from src._apps.server.testing import override_database, reset_database_override
from src.ai_usage.interface.server.bootstrap.ai_usage_bootstrap import (
    create_ai_usage_container,
)
from src.ai_usage.interface.server.routers import ai_usage_router
from tests.factories.ai_usage_factory import (
    make_agent_usage_record,
    make_create_ai_usage_request,
)


@pytest.mark.asyncio
async def test_public_usage_api_is_disabled_by_default():
    async with AsyncClient(
        transport=ASGITransport(app=default_app), base_url="http://localhost"
    ) as client:
        response = await client.get("/v1/usage")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_enabled_usage_api_lists_summarizes_and_gets_detail(
    usage_api_app: FastAPI,
):
    app = usage_api_app
    service = app.state.container.ai_usage_container().ai_usage_service()
    created = await service.record_usage_data(
        make_create_ai_usage_request(call_id="e2e-call")
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        list_response = await client.get("/v1/usage")
        summary_response = await client.get("/v1/usage/summary")
        detail_response = await client.get(f"/v1/usage/{created.id}")

    assert list_response.status_code == 200
    assert list_response.json()["data"][0]["callId"] == "e2e-call"
    assert summary_response.status_code == 200
    assert summary_response.json()["data"]["totalTokens"] >= 21
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["id"] == created.id


@pytest.mark.asyncio
async def test_usage_api_returns_the_parent_call_id(usage_api_app: FastAPI):
    app = usage_api_app
    service = app.state.container.ai_usage_container().ai_usage_service()
    child = await service.record_usage_data(
        make_agent_usage_record(call_id="e2e-child", parent_call_id="e2e-root")
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        response = await client.get(f"/v1/usage/{child.id}")

    assert response.status_code == 200
    assert response.json()["data"]["parentCallId"] == "e2e-root"


@pytest.fixture
def usage_api_app(test_db) -> Iterator[FastAPI]:
    app = _build_usage_api_app(test_db)
    yield app
    # A fixture teardown, not a shutdown handler: ASGITransport sends no lifespan
    # events, so a handler never ran (and Starlette 1.0 removed add_event_handler).
    reset_database_override(app)


def _build_usage_api_app(test_db) -> FastAPI:
    app = FastAPI()
    container = create_server_container()
    app.state.container = container
    override_database(app, test_db)
    create_ai_usage_container(ai_usage_container=container.ai_usage_container)  # pyright: ignore[reportArgumentType]
    app.include_router(router=ai_usage_router.router, prefix="/v1", tags=["AI Usage"])
    return app
