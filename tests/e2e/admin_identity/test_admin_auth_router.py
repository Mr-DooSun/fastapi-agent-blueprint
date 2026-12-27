"""End-to-end tests for the admin auth API (/v1/admin/*, ADR 049 admin realm)."""

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy import text, update

from src._apps.server.app import app
from src._core.common.security import hash_password
from src.admin_identity.domain.dtos.admin_identity_dto import CreateAdminAccountDTO
from src.admin_identity.infrastructure.database.models.admin_identity_model import (
    AdminIdentityModel,
)


class _BootstrapSeed(BaseModel):
    username: str
    full_name: str
    email: str
    password: str
    is_bootstrap_admin: bool = True


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _seed_real_admin(username: str, password: str) -> int:
    service = app.state.container.admin_identity_container.admin_identity_service()
    created = await service.create_admin_account(
        CreateAdminAccountDTO(
            username=username,
            full_name="Real Admin",
            email=f"{username}@example.com",
            permissions=["user"],
        ),
        temp_password="TempPass12345",  # noqa: S106  # gitleaks:allow
    )
    await service.change_admin_password(created.id, password)
    return created.id


async def _seed_bootstrap_admin(username: str, password: str) -> None:
    service = app.state.container.admin_identity_container.admin_identity_service()
    await service._admin_repository.insert_data(
        _BootstrapSeed(
            username=username,
            full_name="Bootstrap",
            email=f"{username}@example.com",
            password=hash_password(password),
        )
    )


@pytest.mark.asyncio
async def test_admin_login_refresh_logout_flow():
    await _seed_real_admin("flowadmin", "RealAdminPass123")

    async with _client() as client:
        login = await client.post(
            "/v1/admin/login",
            json={"username": "flowadmin", "password": "RealAdminPass123"},
        )
        assert login.status_code == 200, login.text
        data = login.json()["data"]
        assert data["tokenType"] == "bearer"
        assert data["admin"]["username"] == "flowadmin"
        assert "password" not in data["admin"]

        refresh = await client.post(
            "/v1/admin/refresh", json={"refreshToken": data["refreshToken"]}
        )
        assert refresh.status_code == 200, refresh.text
        new_refresh = refresh.json()["data"]["refreshToken"]

        logout = await client.post(
            "/v1/admin/logout", json={"refreshToken": new_refresh}
        )
        assert logout.status_code == 200
        assert logout.json()["data"] is True


@pytest.mark.asyncio
async def test_admin_token_is_rejected_on_customer_route():
    """Reverse trust boundary: an admin-realm token must NOT authenticate on a
    customer route (/v1/auth/me) — it fails the customer verifier."""
    await _seed_real_admin("crossadmin", "RealAdminPass123")

    async with _client() as client:
        login = await client.post(
            "/v1/admin/login",
            json={"username": "crossadmin", "password": "RealAdminPass123"},
        )
        admin_token = login.json()["data"]["accessToken"]
        me = await client.get(
            "/v1/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
        )

    assert me.status_code == 401, me.text


@pytest.mark.asyncio
async def test_admin_login_rejects_wrong_password():
    await _seed_real_admin("pwadmin", "RealAdminPass123")

    async with _client() as client:
        resp = await client.post(
            "/v1/admin/login",
            json={"username": "pwadmin", "password": "WrongPass999"},
        )

    assert resp.status_code == 401
    assert resp.json()["errorCode"] == "INVALID_CREDENTIALS"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("username", "raw_text"),
    [
        ("brokenperms", None),
        ("brokenperms_word", "docs"),
        ("brokenperms_quotes", "['accounts']"),
        ("brokenperms_commas", "accounts,docs"),
        ("brokenperms_empty", ""),
    ],
)
async def test_admin_login_with_malformed_permissions_grants_none(
    test_db, username, raw_text
):
    """The stored value used to fail the login itself with a 500 (#516)."""
    if raw_text is not None and test_db.async_engine.dialect.name != "sqlite":
        pytest.skip("this database refuses text that is not JSON")
    admin_id = await _seed_real_admin(username, "RealAdminPass123")
    async with test_db.session() as session:
        await session.execute(
            update(AdminIdentityModel)
            .where(AdminIdentityModel.id == admin_id)
            .values(permissions={"user": True})
        )
        if raw_text is not None:
            await session.execute(
                text("UPDATE admin_identity SET permissions = :raw WHERE id = :id"),
                {"raw": raw_text, "id": admin_id},
            )
        await session.commit()

    async with _client() as client:
        resp = await client.post(
            "/v1/admin/login",
            json={"username": username, "password": "RealAdminPass123"},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["admin"]["permissions"] == []


@pytest.mark.asyncio
async def test_admin_login_rejects_bootstrap_admin():
    """Bootstrap admins are setup-only — the token API must not mint for them."""
    await _seed_bootstrap_admin("bootadmin", "BootPass12345")

    async with _client() as client:
        resp = await client.post(
            "/v1/admin/login",
            json={"username": "bootadmin", "password": "BootPass12345"},
        )

    assert resp.status_code == 401
    assert resp.json()["errorCode"] == "INVALID_CREDENTIALS"


@pytest.mark.asyncio
async def test_a_password_change_ends_admin_tokens_and_browser_sessions():
    admin_id = await _seed_real_admin("newpwadmin", "RealAdminPass123")
    container = app.state.container.admin_identity_container
    session_before = await container.admin_auth_use_case().get_admin_session(admin_id)
    assert session_before.credential
    assert session_before.credential not in repr(session_before)

    async with _client() as client:
        login = await client.post(
            "/v1/admin/login",
            json={"username": "newpwadmin", "password": "RealAdminPass123"},
        )
        header = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
        before = await client.get("/v1/users", headers=header)

        await container.admin_identity_service().change_admin_password(
            admin_id, "ChangedPass123"
        )
        after = await client.get("/v1/users", headers=header)

    assert before.status_code == 200, before.text
    assert after.status_code == 401
    session_after = await container.admin_auth_use_case().get_admin_session(admin_id)
    assert session_after.credential != session_before.credential
