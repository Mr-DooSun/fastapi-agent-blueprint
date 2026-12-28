from __future__ import annotations

import secrets
from collections.abc import Sequence

import structlog

from src._core.common.security import verify_password_async
from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.admin.permission_registry import AdminPermissionRegistry
from src.admin_identity.domain.dtos.admin_identity_dto import (
    AdminIdentityDTO,
    CreateAdminAccountDTO,
)
from src.admin_identity.domain.exceptions.admin_identity_exceptions import (
    AdminAccountGoneException,
    AdminInvalidCredentialsException,
    AdminLastAccountsGuardException,
    AdminPermissionsChangedException,
    AdminSelfActionForbiddenException,
    AdminSetupForbiddenException,
    AdminUnknownPermissionException,
)
from src.admin_identity.domain.services.admin_auth_service import AdminAuthService
from src.admin_identity.domain.services.admin_identity_service import (
    AdminIdentityService,
)

_logger = structlog.stdlib.get_logger(__name__)


class AdminAccountUseCase:
    """Handles admin account lifecycle: setup, create, delete, permissions, password."""

    def __init__(
        self,
        admin_auth_service: AdminAuthService,
        admin_identity_service: AdminIdentityService,
        permission_registry: AdminPermissionRegistry,
    ) -> None:
        self._admin_auth_service = admin_auth_service
        self._admin_identity_service = admin_identity_service
        self._permission_registry = permission_registry

    def get_available_permission_keys(self) -> list[str]:
        return self._permission_registry.all_keys()

    # ── Setup (one-time first-admin creation) ──

    async def verify_bootstrap_for_setup(self, username: str, password: str) -> None:
        """Verify bootstrap credentials and confirm setup is still needed."""
        if await self._admin_identity_service.has_real_admin_exists():
            raise AdminSetupForbiddenException()
        admin = await self._admin_auth_service.verify_credentials(username, password)
        if not admin.is_bootstrap_admin:
            raise AdminSetupForbiddenException()

    async def create_first_admin(
        self,
        username: str,
        full_name: str,
        email: str,
        bootstrap_username: str,
    ) -> tuple[AdminIdentityDTO, str]:
        """Create the first real admin with all permissions, then delete bootstrap."""
        if await self._admin_identity_service.has_real_admin_exists():
            raise AdminSetupForbiddenException()

        temp_password = secrets.token_urlsafe(16)
        all_permissions = self._permission_registry.all_keys()

        new_admin = await self._admin_identity_service.create_admin_account(
            CreateAdminAccountDTO(
                username=username,
                full_name=full_name,
                email=email,
                permissions=all_permissions,
            ),
            temp_password=temp_password,
        )

        deleted = await self._admin_identity_service.delete_by_username(
            bootstrap_username
        )
        if not deleted:
            _logger.warning(
                "admin_bootstrap_user_delete_failed",
                bootstrap_username=bootstrap_username,
                new_admin_id=new_admin.id,
            )

        _logger.info(
            "admin_first_account_created",
            admin_id=new_admin.id,
            username=new_admin.username,
        )
        return new_admin, temp_password

    # ── Account management ──

    async def list_admin_accounts(self) -> list[AdminIdentityDTO]:
        return await self._admin_identity_service.select_all_admins()

    async def create_account(
        self, dto: CreateAdminAccountDTO
    ) -> tuple[AdminIdentityDTO, str]:
        self._refuse_unknown_keys(dto.permissions)
        temp_password = secrets.token_urlsafe(16)
        new_admin = await self._admin_identity_service.create_admin_account(
            dto, temp_password=temp_password
        )
        _logger.info(
            "admin_account_created",
            admin_id=new_admin.id,
            username=new_admin.username,
        )
        return new_admin, temp_password

    async def get_account(self, admin_id: int, username: str) -> AdminIdentityDTO:
        """The account as stored now.

        ``username`` is the one the caller was shown. A database may use the ID of a
        deleted row again, so the ID alone can name a different account by now.
        """
        try:
            admin = await self._admin_identity_service.get_data_by_data_id(
                data_id=admin_id
            )
        except BaseCustomException as exc:
            if exc.status_code == 404:
                raise AdminAccountGoneException() from exc
            raise
        if admin.username != username:
            raise AdminAccountGoneException()
        return admin

    async def delete_account(
        self, admin_id: int, username: str, requesting_admin_id: int
    ) -> AdminIdentityDTO:
        """Delete the account the caller was shown. Returns it as it was stored."""
        if admin_id == requesting_admin_id:
            raise AdminSelfActionForbiddenException()

        remaining = (
            await self._admin_identity_service.count_accounts_permission_holders(
                exclude_admin_id=admin_id
            )
        )
        if remaining == 0:
            raise AdminLastAccountsGuardException()

        deleted = await self._admin_identity_service.delete_admin_account(
            admin_id, username=username
        )
        if deleted is None:
            raise AdminAccountGoneException()
        _logger.info("admin_account_deleted", admin_id=admin_id)
        return deleted

    async def update_permissions(
        self,
        admin_id: int,
        username: str,
        permissions: list[str],
        expected_permissions: list[str],
        requesting_admin_id: int,
    ) -> AdminIdentityDTO:
        """Replace the permissions the caller was shown with ``permissions``.

        ``expected_permissions`` are the ones the edit started from. If the account
        holds others by now, nothing is stored: the edit would undo a change its
        author never saw.
        """
        admin = await self.get_account(admin_id, username)
        if set(admin.permissions) != set(expected_permissions):
            raise AdminPermissionsChangedException()
        # A stored key that this version does not know may stay (another version
        # wrote it), but no save can add one.
        self._refuse_unknown_keys(permissions, known_from=admin.permissions)

        if "accounts" not in permissions:
            remaining = (
                await self._admin_identity_service.count_accounts_permission_holders(
                    exclude_admin_id=admin_id
                )
            )
            if remaining == 0:
                raise AdminLastAccountsGuardException()

        updated = await self._admin_identity_service.update_admin_permissions(
            admin_id,
            list(dict.fromkeys(permissions)),
            username=username,
            expected=expected_permissions,
        )
        if updated is None:
            raise AdminPermissionsChangedException()
        return updated

    def _refuse_unknown_keys(
        self, permissions: list[str], *, known_from: Sequence[str] = ()
    ) -> None:
        unknown = [
            key
            for key in dict.fromkeys(permissions)
            if not self._permission_registry.is_valid_key(key) and key not in known_from
        ]
        if unknown:
            raise AdminUnknownPermissionException(unknown)

    # ── Password change ──

    async def change_password(
        self,
        admin_id: int,
        current_password: str,
        new_password: str,
    ) -> None:
        """Change an admin's password, clear the temp flag, revoke refresh tokens."""
        admin = await self._admin_auth_service.get_admin_by_id(admin_id)
        if not await verify_password_async(current_password, admin.password):
            raise AdminInvalidCredentialsException()

        await self._admin_identity_service.change_admin_password(admin_id, new_password)
        revoked = await self._admin_auth_service.revoke_all_tokens_for_admin(admin_id)
        _logger.info(
            "admin_password_changed",
            admin_id=admin_id,
            tokens_revoked=revoked,
        )
