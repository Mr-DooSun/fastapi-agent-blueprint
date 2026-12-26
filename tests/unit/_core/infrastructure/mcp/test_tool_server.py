"""The rules every MCP tool call passes through, whatever the transport (#18)."""

from __future__ import annotations

import json
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, Field
from structlog.testing import capture_logs

pytest.importorskip("mcp")

from mcp import Client
from mcp.types import TextContent

from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.mcp.tool_registry import (
    McpToolDeclarationError,
    McpToolRegistry,
    McpToolResult,
)
from src._core.infrastructure.mcp.tool_server import MAX_RESULT_BYTES, McpToolServer


class _Echo(McpToolResult):
    text: str


class _PlainModel(BaseModel):
    password: str


def _registry() -> McpToolRegistry:
    registry = McpToolRegistry()

    @registry.tool(name="echo", description="Echo")
    async def echo(text: Annotated[str, Field(max_length=5)]) -> _Echo:
        return _Echo(text=text)

    @registry.tool(name="missing", description="Expected 4xx")
    async def missing() -> _Echo:
        raise BaseCustomException(status_code=404, message="No such thing")

    @registry.tool(name="unavailable", description="Expected 5xx")
    async def unavailable() -> _Echo:
        raise BaseCustomException(
            status_code=503, message="Try later", error_code="DOWN"
        )

    @registry.tool(name="crash", description="Unexpected")
    async def crash() -> _Echo:
        raise RuntimeError("postgres://user:secret@host")

    @registry.tool(name="huge", description="Too large")
    async def huge() -> _Echo:
        return _Echo(text="x" * MAX_RESULT_BYTES)

    return registry


def _server(user_id: str | None = "7") -> McpToolServer:
    return McpToolServer(
        name="test",
        version="0",
        registry=_registry(),
        current_user_id=lambda: user_id,
    )


async def _call(
    name: str, arguments: dict | None = None, *, user_id: str | None = "7"
) -> tuple[bool | None, str, Any]:
    """Call through a real client; return (is_error, text, log records)."""
    async with Client(_server(user_id)) as client:
        await client.list_tools()
        with capture_logs() as logs:
            result = await client.call_tool(name, arguments or {})
    (content,) = result.content
    assert isinstance(content, TextContent)
    return result.is_error, content.text, logs


class TestCalls:
    async def test_a_valid_call_returns_the_declared_fields(self):
        is_error, text, logs = await _call("echo", {"text": "hi"})
        assert not is_error
        assert json.loads(text) == {"text": "hi"}
        (record,) = logs
        assert record["duration_ms"] >= 0
        assert {k: v for k, v in record.items() if k != "duration_ms"} == {
            "event": "mcp_tool_call",
            "log_level": "info",
            "tool": "echo",
            "user_id": "7",
            "outcome": "ok",
        }

    async def test_a_value_out_of_bounds_is_refused_without_repeating_it(self):
        is_error, text, logs = await _call("echo", {"text": "secret-value"})
        assert is_error
        assert "at most 5 characters" in text
        assert "secret-value" not in text + str(logs)
        assert logs[-1]["outcome"] == "refused"

    async def test_an_undeclared_argument_is_refused(self):
        is_error, text, logs = await _call("echo", {"text": "hi", "as_admin": True})
        assert is_error
        assert text == "Undeclared argument. echo accepts: text"
        assert "as_admin" not in str(logs)

    async def test_an_unknown_tool_name_is_not_logged(self):
        is_error, _, logs = await _call("no-such-tool")
        assert is_error
        assert logs[-1]["tool"] is None
        assert "no-such-tool" not in str(logs)

    async def test_no_caller_means_no_call(self):
        is_error, text, logs = await _call("echo", {"text": "hi"}, user_id=None)
        assert (is_error, text) == (True, "Authentication required")
        assert logs[-1]["outcome"] == "refused"


class TestFailures:
    async def test_an_expected_error_keeps_its_message(self):
        is_error, text, logs = await _call("missing")
        assert (is_error, text) == (True, "No such thing")
        assert [record["event"] for record in logs] == ["mcp_tool_call"]
        assert logs[0]["outcome"] == "failed"

    async def test_an_expected_server_error_is_also_logged(self):
        is_error, text, logs = await _call("unavailable")
        assert (is_error, text) == (True, "Try later")
        assert [record["event"] for record in logs] == [
            "mcp_tool_failed",
            "mcp_tool_call",
        ]
        assert logs[0]["error_code"] == "DOWN"

    async def test_an_unexpected_error_is_withheld(self):
        is_error, text, logs = await _call("crash")
        assert (is_error, text) == (True, "Error executing tool crash")
        assert logs[-1]["outcome"] == "error"

    async def test_an_oversized_result_is_refused(self):
        is_error, text, _ = await _call("huge")
        assert is_error
        assert text == "The result of huge is too large. Ask for less at once."


class TestDeclaration:
    def test_a_name_can_be_declared_once(self):
        registry = _registry()
        with pytest.raises(McpToolDeclarationError, match="twice"):

            @registry.tool(name="echo", description="Again")
            async def again() -> _Echo:
                raise NotImplementedError

    def test_a_result_must_declare_its_fields(self):
        # Any: the type checker refuses this too, and the check must not rely on it.
        registry: Any = McpToolRegistry()
        with pytest.raises(McpToolDeclarationError, match="McpToolResult"):

            @registry.tool(name="leaky", description="Returns a plain model")
            async def leaky() -> _PlainModel:
                raise NotImplementedError

    def test_the_published_schema_refuses_undeclared_arguments(self):
        for tool in _registry().tools:
            assert tool.parameters["additionalProperties"] is False
