"""Run the MCP server: ``python -m src._apps.mcp``."""

from __future__ import annotations

import importlib.util

from src._core.config import settings


def main() -> None:
    if not settings.mcp_enabled:
        raise SystemExit(
            "The MCP server is disabled. Set MCP_ENABLED=true to start it."
        )
    if importlib.util.find_spec("mcp") is None:
        raise SystemExit(
            "The MCP server needs the `mcp` extra. Install it with:\n"
            "  uv sync --extra mcp"
        )

    import uvicorn

    # ``log_config=None``: uvicorn's own dictConfig would replace the structlog
    # handlers that ``create_app`` installs.
    uvicorn.run(
        "src._apps.mcp.app:create_app",
        factory=True,
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_config=None,
    )


if __name__ == "__main__":
    main()
