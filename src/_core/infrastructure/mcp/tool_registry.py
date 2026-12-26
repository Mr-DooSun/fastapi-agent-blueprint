"""Explicit list of the tools a domain exposes over MCP (#18, ADR 068).

A domain's ``interface/mcp/bootstrap`` receives the registry and declares each
tool on it. Nothing is derived from services, so a new service method is never
exposed by accident.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import get_type_hints

from mcp.server.mcpserver.tools import Tool
from mcp.types import ToolAnnotations
from pydantic import BaseModel


class McpToolResult(BaseModel):
    """Base of every tool result: only the fields a subclass declares are sent."""


class McpToolDeclarationError(RuntimeError):
    """A tool is declared in a way that must not reach a client."""


class McpToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    @property
    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def tool[**P, R: McpToolResult](
        self, *, name: str, description: str
    ) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
        """Declare a read-only tool.

        Bounds belong on the parameters (``Annotated[int, Field(ge=1)]``): the
        same annotation validates the call and is published to the client.
        """

        def register(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
            if name in self._tools:
                raise McpToolDeclarationError(f"MCP tool {name!r} is declared twice")
            returns = get_type_hints(fn).get("return")
            if not (isinstance(returns, type) and issubclass(returns, McpToolResult)):
                raise McpToolDeclarationError(
                    f"MCP tool {name!r} must return a McpToolResult subclass"
                )
            tool = Tool.from_function(
                fn,
                name=name,
                description=description,
                annotations=ToolAnnotations(read_only_hint=True),
                structured_output=True,
            )
            # Published so that clients know; McpToolServer enforces it.
            tool.parameters["additionalProperties"] = False
            self._tools[name] = tool
            return fn

        return register
