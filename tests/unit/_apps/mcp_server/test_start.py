"""When the MCP process refuses to start (#18). Runs without the extra too."""

from __future__ import annotations

import importlib.util

import pytest

from src._apps.mcp import __main__ as runner
from src._core.config import settings


def test_it_is_off_by_default(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "mcp_enabled", False)
    with pytest.raises(SystemExit, match="MCP_ENABLED=true"):
        runner.main()


def test_a_missing_extra_is_explained(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "mcp_enabled", True)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    with pytest.raises(SystemExit, match="uv sync --extra mcp"):
        runner.main()


def test_the_asgi_entry_point_is_off_by_default_too(monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("mcp")
    from src._apps.mcp.app import McpDisabledError, create_app

    monkeypatch.setattr(settings, "mcp_enabled", False)
    with pytest.raises(McpDisabledError):
        create_app()
