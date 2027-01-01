import contextlib
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Lifespan

from src._apps.admin import bootstrap as admin_bootstrap
from src.admin_identity.domain.dtos.admin_identity_dto import AdminIdentityDTO


@contextlib.asynccontextmanager
async def _empty_lifespan(_app):
    yield None


class FakeRouter:
    def __init__(self) -> None:
        self.lifespan_context: Lifespan[Any] = _empty_lifespan


class FakeFastAPI:
    def __init__(self) -> None:
        self.router = FakeRouter()


class FakeAdminIdentityService:
    def __init__(self) -> None:
        self.entity = None

    async def ensure_admin_user(self, entity):
        self.entity = entity
        now = datetime.now(UTC)
        return AdminIdentityDTO(
            id=1,
            username=entity.username,
            full_name=entity.full_name,
            email=entity.email,
            password="hashed",  # noqa: S106
            created_at=now,
            updated_at=now,
        )


def _enable_seed(monkeypatch) -> None:
    monkeypatch.setattr(
        admin_bootstrap,
        "settings",
        SimpleNamespace(
            admin_bootstrap_enabled=True,
            admin_bootstrap_username="admin",
            admin_bootstrap_password="secret",
            admin_bootstrap_email="admin@example.com",
            admin_bootstrap_full_name="Admin User",
        ),
    )


def _container_for(service: FakeAdminIdentityService) -> SimpleNamespace:
    return SimpleNamespace(
        admin_identity_container=SimpleNamespace(admin_identity_service=lambda: service)
    )


@pytest.mark.asyncio
async def test_install_bootstrap_admin_seed_seeds_when_the_app_starts(monkeypatch):
    service = FakeAdminIdentityService()
    app = FakeFastAPI()
    _enable_seed(monkeypatch)

    admin_bootstrap._install_bootstrap_admin_seed(app, _container_for(service))
    assert service.entity is None
    async with app.router.lifespan_context(app):
        pass

    assert service.entity is not None
    assert service.entity.username == "admin"
    assert service.entity.password == "secret"


def test_install_bootstrap_admin_seed_skips_when_disabled(monkeypatch):
    app = FakeFastAPI()
    container = SimpleNamespace()
    monkeypatch.setattr(
        admin_bootstrap,
        "settings",
        SimpleNamespace(admin_bootstrap_enabled=False),
    )

    admin_bootstrap._install_bootstrap_admin_seed(app, container)

    assert app.router.lifespan_context is _empty_lifespan


def test_a_real_fastapi_app_seeds_at_startup_and_keeps_its_startup_handlers(
    monkeypatch,
):
    """On the real class, not a double: Starlette 1.0 removed
    ``add_event_handler`` from the application, which the double still had."""
    service = FakeAdminIdentityService()
    started: list[str] = []
    app = FastAPI(on_startup=[lambda: started.append("startup")])
    _enable_seed(monkeypatch)

    admin_bootstrap._install_bootstrap_admin_seed(app, _container_for(service))
    assert service.entity is None
    with TestClient(app):
        assert service.entity is not None
        assert service.entity.username == "admin"
    assert started == ["startup"]
