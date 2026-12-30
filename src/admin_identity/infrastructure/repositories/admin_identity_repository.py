from typing import cast

from pydantic import BaseModel
from sqlalchemy import CursorResult, LargeBinary, String, delete, select, update
from sqlalchemy import cast as sql_cast

from src._core.domain.validation import collect_unique_field_errors
from src._core.infrastructure.persistence.rdb.base_repository import BaseRepository
from src._core.infrastructure.persistence.rdb.database import Database
from src._core.infrastructure.persistence.rdb.exceptions import DatabaseException
from src._core.infrastructure.persistence.rdb.sqlite_connection import (
    MalformedSqliteText,
)
from src.admin_identity.domain.dtos.admin_identity_dto import (
    AdminIdentityDTO,
    is_permission_list,
)
from src.admin_identity.domain.exceptions.admin_identity_exceptions import (
    AdminAlreadyExistsException,
)
from src.admin_identity.infrastructure.database.models.admin_identity_model import (
    AdminIdentityModel,
)

_ADMIN_UNIQUE_FIELDS = ("username", "email")


class AdminIdentityRepository(BaseRepository[AdminIdentityDTO]):
    def __init__(self, database: Database) -> None:
        super().__init__(
            database=database,
            model=AdminIdentityModel,
            return_entity=AdminIdentityDTO,
        )

    async def insert_data(self, entity: BaseModel) -> AdminIdentityDTO:
        try:
            return await super().insert_data(entity=entity)
        except DatabaseException as exc:
            await self._raise_admin_unique_conflict_if_present(entity, exc)
            raise

    async def update_data_by_data_id(
        self, data_id: int, entity: BaseModel
    ) -> AdminIdentityDTO:
        try:
            return await super().update_data_by_data_id(data_id=data_id, entity=entity)
        except DatabaseException as exc:
            await self._raise_admin_unique_conflict_if_present(
                entity,
                exc,
                exclude_id=data_id,
            )
            raise

    async def select_data_by_username(self, username: str) -> AdminIdentityDTO | None:
        async with self.database.session() as session:
            result = await session.execute(
                select(AdminIdentityModel).where(
                    AdminIdentityModel.username == username
                )
            )
            data = result.scalar_one_or_none()
            if data is None:
                return None
            return AdminIdentityDTO.model_validate(data, from_attributes=True)

    async def has_real_admin(self) -> bool:
        async with self.database.session() as session:
            result = await session.execute(
                select(AdminIdentityModel.id)
                .where(AdminIdentityModel.is_bootstrap_admin.is_(False))
                .limit(1)
            )
            return result.scalar_one_or_none() is not None

    async def delete_data_by_username(self, username: str) -> bool:
        async with self.database.session() as session:
            result = await session.execute(
                select(AdminIdentityModel).where(
                    AdminIdentityModel.username == username
                )
            )
            data = result.scalar_one_or_none()
            if data is None:
                return False
            await session.delete(data)
            await session.commit()
            return True

    async def count_accounts_permission_holders(
        self, exclude_admin_id: int | None = None
    ) -> int:
        async with self.database.session() as session:
            result = await session.execute(select(AdminIdentityModel))
            rows = result.scalars().all()
            return sum(
                1
                for r in rows
                if is_permission_list(r.permissions)
                and "accounts" in (r.permissions or [])
                and (exclude_admin_id is None or r.id != exclude_admin_id)
            )

    async def replace_permissions(
        self,
        admin_id: int,
        permissions: list[str],
        *,
        username: str,
        expected: list[str],
    ) -> AdminIdentityDTO | None:
        # Compared as text: PostgreSQL has no equality for JSON, and only the exact
        # text that was read says that nobody wrote in between.
        stored_text = sql_cast(AdminIdentityModel.permissions, String)
        is_account = (
            AdminIdentityModel.id == admin_id,
            AdminIdentityModel.username == username,
        )
        async with self.database.session() as session:
            row = (
                await session.execute(
                    select(AdminIdentityModel, stored_text.label("stored_text")).where(
                        *is_account
                    )
                )
            ).one_or_none()
            if row is None:
                return None
            model, read_text = row
            read = AdminIdentityDTO.model_validate(model, from_attributes=True)
            if set(read.permissions) != set(expected):
                return None
            if isinstance(read_text, MalformedSqliteText):
                # Non-UTF-8 SQLite TEXT cannot roundtrip as UTF-8 bind text (#556).
                stored_unchanged = sql_cast(
                    AdminIdentityModel.permissions, LargeBinary
                ).is_(read_text.raw_bytes)
            else:
                stored_unchanged = stored_text.is_not_distinct_from(read_text)
            result = await session.execute(
                update(AdminIdentityModel)
                .where(*is_account, stored_unchanged)
                .values(permissions=permissions)
                .execution_options(synchronize_session=False)
            )
            if cast(CursorResult, result).rowcount != 1:
                return None
            await session.commit()
            await session.refresh(model)
            return AdminIdentityDTO.model_validate(model, from_attributes=True)

    async def delete_account(
        self, admin_id: int, *, username: str
    ) -> AdminIdentityDTO | None:
        is_account = (
            AdminIdentityModel.id == admin_id,
            AdminIdentityModel.username == username,
        )
        async with self.database.session() as session:
            model = (
                await session.execute(select(AdminIdentityModel).where(*is_account))
            ).scalar_one_or_none()
            if model is None:
                return None
            deleted = AdminIdentityDTO.model_validate(model, from_attributes=True)
            result = await session.execute(
                delete(AdminIdentityModel)
                .where(*is_account)
                .execution_options(synchronize_session=False)
            )
            if cast(CursorResult, result).rowcount != 1:
                return None
            await session.commit()
            return deleted

    async def select_all_admins(self) -> list[AdminIdentityDTO]:
        async with self.database.session() as session:
            result = await session.execute(select(AdminIdentityModel))
            rows = result.scalars().all()
            return [
                AdminIdentityDTO.model_validate(r, from_attributes=True) for r in rows
            ]

    async def _raise_admin_unique_conflict_if_present(
        self,
        entity: BaseModel,
        exc: DatabaseException,
        *,
        exclude_id: int | None = None,
    ) -> None:
        if exc.error_code != "DB_INTEGRITY_ERROR":
            return
        errors = await collect_unique_field_errors(
            self,
            entity,
            _ADMIN_UNIQUE_FIELDS,
            exclude_id=exclude_id,
        )
        if errors:
            raise AdminAlreadyExistsException(errors=errors) from exc
