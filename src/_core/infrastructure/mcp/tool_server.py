"""The one path every MCP tool call takes (#18, ADR 068).

The SDK validates declared arguments and withholds the text of unexpected
errors. This adds what it does not do: refuse undeclared arguments, pass on the
curated message of an expected error, bound the result, and write one log record
per call without arguments, results or tokens.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import structlog
from mcp.server.auth.provider import TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult

from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.llm.error_mapper import try_map_llm_error
from src._core.infrastructure.mcp.tool_registry import McpToolRegistry

MAX_RESULT_BYTES = 256 * 1024

_logger = structlog.stdlib.get_logger(__name__)


class McpToolServer(MCPServer):
    def __init__(
        self,
        *,
        name: str,
        version: str,
        registry: McpToolRegistry,
        current_user_id: Callable[[], str | None],
        token_verifier: TokenVerifier | None = None,
        auth: AuthSettings | None = None,
    ) -> None:
        super().__init__(
            name,
            version=version,
            tools=registry.tools,
            token_verifier=token_verifier,
            auth=auth,
            log_level=None,
        )
        self._parameters = {tool.name: tool.parameters for tool in registry.tools}
        self._current_user_id = current_user_id
        # Its INFO record per failed call repeats the message, which can name an
        # argument value. ``mcp_tool_call`` below covers those calls; tracebacks
        # of unexpected errors are ERROR and stay.
        logging.getLogger("mcp.server.mcpserver.server").setLevel(logging.WARNING)

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        started = time.perf_counter()
        user_id = self._current_user_id()
        outcome = "cancelled"
        try:
            if user_id is None:
                raise ToolError("Authentication required")
            self._refuse_undeclared_arguments(name, arguments)
            result = await super().call_tool(name, arguments, context)
            _refuse_oversized_result(name, result)
            outcome = "ok"
            return result
        except UnexpectedToolError as exc:
            expected = _expected_error(exc.__cause__)
            if expected is None:
                outcome = "error"
                raise
            outcome = "failed"
            raise ToolError(expected.message) from exc
        except ToolError:
            outcome = "refused"
            raise
        finally:
            _logger.info(
                "mcp_tool_call",
                # A client chooses the name it calls, so an unknown one is not
                # copied into the log.
                tool=name if name in self._parameters else None,
                user_id=user_id,
                outcome=outcome,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )

    def _refuse_undeclared_arguments(
        self, name: str, arguments: dict[str, Any]
    ) -> None:
        parameters = self._parameters.get(name)
        if parameters is None:
            return  # the SDK answers for an unknown tool
        declared = parameters.get("properties", {})
        if any(argument not in declared for argument in arguments):
            allowed = ", ".join(sorted(declared)) or "none"
            raise ToolError(f"Undeclared argument. {name} accepts: {allowed}")


def _expected_error(cause: BaseException | None) -> BaseCustomException | None:
    """The curated error behind ``cause``, if its message may be sent.

    Same rule as the HTTP exception handlers: a ``BaseCustomException`` carries a
    message written for the caller, and a provider SDK error maps to one. A 5xx
    is logged here because nothing else would record what broke.
    """
    if isinstance(cause, BaseCustomException):
        expected = cause
    elif isinstance(cause, Exception):
        expected = try_map_llm_error(cause)
    else:
        expected = None
    if expected is not None and expected.status_code >= 500:
        _logger.error("mcp_tool_failed", exc_info=cause, error_code=expected.error_code)
    return expected


def _refuse_oversized_result(
    name: str, result: CallToolResult | InputRequiredResult
) -> None:
    if len(result.model_dump_json(by_alias=True).encode()) > MAX_RESULT_BYTES:
        raise ToolError(f"The result of {name} is too large. Ask for less at once.")
