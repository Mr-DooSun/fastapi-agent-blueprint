from collections.abc import Sequence

from src._core.domain.validation import ValidationErrorDetail, ValidationFailed
from src._core.exceptions.base_exception import BaseCustomException


class AdminUnauthorizedException(BaseCustomException):
    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Authentication required",
            error_code="UNAUTHORIZED",
        )


class AdminInvalidCredentialsException(BaseCustomException):
    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Invalid credentials",
            error_code="INVALID_CREDENTIALS",
        )


class AdminTokenExpiredException(BaseCustomException):
    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Token has expired",
            error_code="TOKEN_EXPIRED",
        )


class AdminInvalidTokenException(BaseCustomException):
    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Invalid token",
            error_code="INVALID_TOKEN",
        )


class AdminRefreshTokenRevokedException(BaseCustomException):
    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Refresh token has been revoked",
            error_code="REFRESH_TOKEN_REVOKED",
        )


class AdminForbiddenException(BaseCustomException):
    """Authenticated caller is not an admin (admin-realm route)."""

    def __init__(self) -> None:
        super().__init__(
            status_code=403,
            message="Forbidden",
            error_code="FORBIDDEN",
        )


class AdminAlreadyExistsException(ValidationFailed):
    def __init__(
        self,
        *,
        errors: Sequence[ValidationErrorDetail] | None = None,
    ) -> None:
        if errors is None:
            errors = (
                ValidationErrorDetail(
                    field="username",
                    message="username already exists",
                    type="unique",
                ),
            )
        super().__init__(
            errors,
            status_code=409,
            message="Admin account already exists",
            error_code="ADMIN_ALREADY_EXISTS",
        )


class AdminSetupRequiredException(BaseCustomException):
    """Bootstrap credential used when no real admin exists — route to setup wizard."""

    def __init__(self) -> None:
        super().__init__(
            status_code=403,
            message="Initial admin setup required",
            error_code="ADMIN_SETUP_REQUIRED",
        )


class AdminCredentialDisabledException(BaseCustomException):
    """Bootstrap credential used after a real admin already exists — generic block."""

    def __init__(self) -> None:
        super().__init__(
            status_code=401,
            message="Invalid credentials",
            error_code="INVALID_CREDENTIALS",
        )


class AdminSetupForbiddenException(BaseCustomException):
    """Direct access to /admin/setup when a real admin already exists."""

    def __init__(self) -> None:
        super().__init__(
            status_code=403,
            message="Admin setup is not available",
            error_code="ADMIN_SETUP_FORBIDDEN",
        )


class AdminLastAccountsGuardException(BaseCustomException):
    """Blocked because action would remove the last accounts-permission holder."""

    def __init__(self) -> None:
        super().__init__(
            status_code=409,
            message="Cannot remove the last admin with accounts permission",
            error_code="ADMIN_LAST_ACCOUNTS_GUARD",
        )


class AdminSelfActionForbiddenException(BaseCustomException):
    """Admin attempted a self-delete or self-lockout action."""

    def __init__(self) -> None:
        super().__init__(
            status_code=400,
            message="Cannot perform this action on your own account",
            error_code="ADMIN_SELF_ACTION_FORBIDDEN",
        )


class AdminAccountGoneException(BaseCustomException):
    """The account a dialog was opened for is no longer behind its ID."""

    def __init__(self) -> None:
        super().__init__(
            status_code=404,
            message="This admin account no longer exists",
            error_code="ADMIN_ACCOUNT_GONE",
        )


class AdminPermissionsChangedException(BaseCustomException):
    """The stored permissions are not the ones the edit started from."""

    def __init__(self) -> None:
        super().__init__(
            status_code=409,
            message=(
                "Permissions changed since you opened this. Review and save again."
            ),
            error_code="ADMIN_PERMISSIONS_CHANGED",
        )


class AdminUnknownPermissionException(BaseCustomException):
    """A key that no page of this version uses, and that the account does not hold."""

    def __init__(self, keys: Sequence[str]) -> None:
        super().__init__(
            status_code=400,
            message="Unknown permission: " + ", ".join(keys),
            error_code="ADMIN_UNKNOWN_PERMISSION",
        )
