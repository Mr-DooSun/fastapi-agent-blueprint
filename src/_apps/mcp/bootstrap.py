from __future__ import annotations

import importlib
import importlib.util

import structlog
from asgi_correlation_id import CorrelationIdMiddleware
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from starlette.applications import Starlette

from src._apps.mcp.auth import CustomerTokenVerifier, token_user_id
from src._core.config import settings
from src._core.infrastructure.discovery import discover_domains
from src._core.infrastructure.logging.configure import configure_logging
from src._core.infrastructure.logging.request_log_middleware import (
    RequestLogMiddleware,
)
from src._core.infrastructure.mcp.tool_registry import McpToolRegistry
from src._core.infrastructure.mcp.tool_server import McpToolServer
from src._core.infrastructure.observability.otel_bootstrap import (
    maybe_configure_otel,
)

MCP_PATH = "/mcp"
# Kept in step with pyproject.toml by tests/unit/_apps/mcp_server/test_exposed_tools.py.
SERVER_VERSION = "0.12.0"
MAX_REQUEST_BYTES = 1024 * 1024

_LOOPBACK = ("127.0.0.1:*", "localhost:*", "[::1]:*")

_logger = structlog.stdlib.get_logger("src._apps.mcp.bootstrap")


def configure_process() -> None:
    configure_logging(
        log_level=settings.log_level,
        json_logs=settings.effective_log_json,
    )
    maybe_configure_otel(settings, service_name="fastapi-agent-blueprint-mcp")


def register_domain_tools(container) -> McpToolRegistry:
    """Collect the tools of every domain that has an MCP bootstrap module.

    Only the absence of that module skips a domain. An import error inside it is
    raised: a tool that silently disappears is harder to notice than a process
    that does not start.
    """
    registry = McpToolRegistry()
    for name in discover_domains():
        if importlib.util.find_spec(f"src.{name}.interface.mcp") is None:
            _logger.debug("domain_mcp_bootstrap_skipped", domain=name)
            continue
        module = importlib.import_module(
            f"src.{name}.interface.mcp.bootstrap.{name}_bootstrap"
        )
        bootstrap_fn = getattr(module, f"bootstrap_{name}_domain")
        bootstrap_fn(
            registry=registry,
            **{f"{name}_container": getattr(container, f"{name}_container")},
        )
    _logger.info("mcp_tools_registered", tools=[tool.name for tool in registry.tools])
    return registry


def build_http_app(container) -> Starlette:
    """The Streamable HTTP application. Every request needs a customer token."""
    server = McpToolServer(
        name="fastapi-agent-blueprint",
        version=SERVER_VERSION,
        registry=register_domain_tools(container),
        current_user_id=token_user_id,
        token_verifier=CustomerTokenVerifier(container.auth_container().auth_use_case),
        # Required by the SDK next to a token verifier. With no
        # ``resource_server_url`` it publishes no OAuth metadata, so this URL is
        # not sent to anyone: this server is not an OAuth resource server.
        auth=AuthSettings(
            issuer_url=AnyHttpUrl("http://localhost"), resource_server_url=None
        ),
    )
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        # No session state, so any instance can answer any request.
        stateless_http=True,
        json_response=True,
        json_cancel_on_disconnect=True,
        max_request_body_size=MAX_REQUEST_BYTES,
        transport_security=TransportSecuritySettings(
            allowed_hosts=settings.mcp_allowed_hosts or list(_LOOPBACK),
            allowed_origins=settings.mcp_allowed_origins,
        ),
    )
    # The last one added is the outermost: the request ID exists before the log
    # middleware binds it.
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    return app
