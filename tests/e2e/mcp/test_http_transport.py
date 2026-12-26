"""The MCP server over real HTTP, called by the SDK's own client (#18)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal
from uuid import uuid4

import pytest

pytest.importorskip("mcp")

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from src._apps.mcp import bootstrap
from src._core.common.jwt_codec import JwtCodecConfig, JwtTokenCodec
from src._core.config import settings
from src._core.infrastructure.mcp.tool_registry import McpToolRegistry, McpToolResult
from src.auth.interface.server.schemas.auth_schema import RegisterRequest
from src.docs.interface.mcp.tools.docs_tools import MAX_CONTENT_CHARS
from src.docs.interface.server.schemas.docs_schema import CreateDocumentRequest
from tests.e2e.mcp.conftest import serve

_LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}


class _Done(McpToolResult):
    done: bool


async def _register(container) -> Any:
    name = uuid4().hex[:12]
    return await (
        container.auth_container()
        .auth_use_case()
        .register(
            RegisterRequest(
                username=name,
                full_name="MCP Caller",
                email=f"{name}@example.com",
                password="correct horse",
            )
        )
    )


@pytest.fixture
async def tokens(mcp_container) -> Any:
    return await _register(mcp_container)


@pytest.fixture
async def document(mcp_container) -> Any:
    # Row only: ingestion is not what these tests are about.
    return await (
        mcp_container.docs_container()
        .document_service()
        .create_without_ingestion(
            CreateDocumentRequest(
                title="Refund policy", content="a" * MAX_CONTENT_CHARS + "tail"
            )
        )
    )


def _http(token: str) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=10)


async def _post(url: str, headers: dict[str, str], **kwargs: Any) -> httpx2.Response:
    async with httpx2.AsyncClient(timeout=10) as http:
        return await http.post(url, headers=_HEADERS | headers, **kwargs)


@pytest.mark.parametrize(
    ("mode", "protocol"), [("auto", "2026-07-28"), ("legacy", "2025-11-25")]
)
async def test_a_client_lists_and_calls_the_tools(
    mcp_url: str,
    tokens,
    document,
    mode: Literal["auto", "legacy"],
    protocol: str,
):
    async with _http(tokens.access_token) as http:
        transport = streamable_http_client(mcp_url, http_client=http)
        async with Client(transport, mode=mode) as client:
            assert client.session.protocol_version == protocol
            tools = {tool.name for tool in (await client.list_tools()).tools}
            assert tools == {"docs_list_documents", "docs_get_document"}

            listed = await client.call_tool("docs_list_documents", {"page_size": 1})
            first = await client.call_tool(
                "docs_get_document", {"document_id": document.id}
            )
            assert first.structured_content is not None
            rest = await client.call_tool(
                "docs_get_document",
                {
                    "document_id": document.id,
                    "offset": first.structured_content["next_offset"],
                },
            )
            absent = await client.call_tool(
                "docs_get_document", {"document_id": 2**31 - 1}
            )
            too_many = await client.call_tool("docs_list_documents", {"page_size": 21})

    assert listed.structured_content is not None
    (summary,) = listed.structured_content["documents"]
    assert set(summary) == {"id", "title", "source", "created_at", "updated_at"}
    assert len(first.structured_content["content"]) == MAX_CONTENT_CHARS
    assert first.structured_content["content_length"] == MAX_CONTENT_CHARS + 4
    assert rest.structured_content is not None
    assert rest.structured_content["content"] == "tail"
    assert rest.structured_content["next_offset"] is None
    assert absent.is_error
    (reason,) = absent.content
    assert isinstance(reason, TextContent)
    assert "not found" in reason.text
    assert too_many.is_error


def _signed(
    subject: str,
    *,
    secret: str = settings.jwt_secret_key,
    issuer: str = settings.jwt_issuer,
    audience: str = settings.jwt_audience,
    minutes: int = 15,
) -> str:
    config = JwtCodecConfig(
        secret_key=secret,
        algorithm="HS256",
        access_token_minutes=minutes,
        refresh_token_days=1,
        issuer=issuer,
        audience=audience,
        leeway_seconds=0,
    )
    return JwtTokenCodec(config).encode(subject=subject, token_type="access")


class TestAuthentication:
    async def test_the_control_token_is_accepted(self, mcp_url: str, tokens):
        """``_signed`` makes valid tokens, so the refusals below are not trivial."""
        token = _signed(str(tokens.user.id))
        response = await _post(
            mcp_url, {"Authorization": f"Bearer {token}"}, json=_LIST_TOOLS
        )
        assert response.status_code == 200

    async def test_no_token_is_refused(self, mcp_url: str):
        response = await _post(mcp_url, {}, json=_LIST_TOOLS)
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Bearer")

    @pytest.mark.parametrize(
        "kind", ["malformed", "expired", "forged", "refresh", "admin"]
    )
    async def test_a_wrong_token_is_refused(self, mcp_url: str, tokens, kind: str):
        user_id = str(tokens.user.id)
        token = {
            "malformed": "not-a-token",
            "expired": _signed(user_id, minutes=-5),
            "forged": _signed(user_id, secret="f" * 32),
            "refresh": tokens.refresh_token,
            "admin": _signed(
                user_id,
                secret=settings.admin_jwt_secret_key,
                issuer=settings.admin_jwt_issuer,
                audience=settings.admin_jwt_audience,
            ),
        }[kind]
        response = await _post(
            mcp_url, {"Authorization": f"Bearer {token}"}, json=_LIST_TOOLS
        )
        assert response.status_code == 401

    async def test_a_deleted_user_loses_access_at_once(
        self, mcp_url: str, mcp_container, test_db
    ):
        tokens = await _register(mcp_container)
        header = {"Authorization": f"Bearer {tokens.access_token}"}
        assert (await _post(mcp_url, header, json=_LIST_TOOLS)).status_code == 200

        auth = mcp_container.auth_container()
        await _delete_user(test_db, auth, tokens.user.id)

        assert (await _post(mcp_url, header, json=_LIST_TOOLS)).status_code == 401


async def _delete_user(test_db, auth, user_id: int) -> None:
    from sqlalchemy import delete

    from src.auth.infrastructure.database.models.refresh_token_model import (
        RefreshTokenModel,
    )

    async with test_db.session() as session:
        await session.execute(
            delete(RefreshTokenModel).where(RefreshTokenModel.user_id == user_id)
        )
        await session.commit()
    await auth.user_service().delete_data_by_data_id(data_id=user_id)


class TestRequestLimits:
    @pytest.mark.parametrize(
        ("header", "status"),
        [
            ({"Origin": "https://evil.example"}, 403),
            ({"Host": "evil.example"}, 421),
        ],
    )
    async def test_a_foreign_origin_or_host_is_refused(
        self, mcp_url: str, tokens, header: dict[str, str], status: int
    ):
        response = await _post(
            mcp_url,
            {"Authorization": f"Bearer {tokens.access_token}"} | header,
            json=_LIST_TOOLS,
        )
        assert response.status_code == status

    async def test_an_oversized_body_is_refused(self, mcp_url: str, tokens):
        response = await _post(
            mcp_url,
            {
                "Authorization": f"Bearer {tokens.access_token}",
                "Content-Type": "application/json",
            },
            content=b" " * (bootstrap.MAX_REQUEST_BYTES + 1),
        )
        assert response.status_code == 413


async def test_a_disconnect_cancels_the_call_and_the_server_goes_on(
    mcp_container, tokens, monkeypatch: pytest.MonkeyPatch
):
    started, cancelled = asyncio.Event(), asyncio.Event()

    def with_a_slow_tool(container) -> McpToolRegistry:
        registry = McpToolRegistry()

        @registry.tool(name="slow", description="Never finishes")
        async def slow() -> _Done:
            started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return _Done(done=True)

        return registry

    monkeypatch.setattr(bootstrap, "register_domain_tools", with_a_slow_tool)
    async with serve(bootstrap.build_http_app(mcp_container)) as url:

        async def call_slow() -> None:
            async with _http(tokens.access_token) as http:
                transport = streamable_http_client(url, http_client=http)
                async with Client(transport, mode="2026-07-28") as client:
                    await client.session.call_tool("slow", {})

        call = asyncio.create_task(call_slow())
        async with asyncio.timeout(10):
            await started.wait()
            call.cancel()
            await cancelled.wait()
        await asyncio.gather(call, return_exceptions=True)

        header = {"Authorization": f"Bearer {tokens.access_token}"}
        assert (await _post(url, header, json=_LIST_TOOLS)).status_code == 200
