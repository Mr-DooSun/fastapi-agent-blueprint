from datetime import UTC, datetime
from typing import cast

from sqlalchemy import CursorResult, delete, select

from src._core.exceptions.base_exception import BaseCustomException
from src._core.infrastructure.persistence.rdb.base_repository import BaseRepository
from src._core.infrastructure.persistence.rdb.database import Database

from ...domain.dtos.link_dto import LinkDTO
from ..database.models.link_model import LinkModel

_DELETE_BATCH_SIZE = 1000


class LinkRepository(BaseRepository[LinkDTO]):
    def __init__(self, database: Database) -> None:
        super().__init__(
            database=database,
            model=LinkModel,
            return_entity=LinkDTO,
        )

    async def select_data_by_short_code(self, short_code: str) -> LinkDTO:
        async with self.database.session() as session:
            result = await session.execute(
                select(LinkModel).where(LinkModel.short_code == short_code)
            )
            data = result.scalar_one_or_none()
            if data is None:
                raise BaseCustomException(
                    status_code=404,
                    message=f"Link with short code [ {short_code} ] not found",
                )
            return LinkDTO.model_validate(data, from_attributes=True)

    async def delete_data_by_short_code(self, short_code: str) -> bool:
        async with self.database.session() as session:
            result = await session.execute(
                select(LinkModel).where(LinkModel.short_code == short_code)
            )
            data = result.scalar_one_or_none()
            if data is None:
                raise BaseCustomException(
                    status_code=404,
                    message=f"Link with short code [ {short_code} ] not found",
                )
            await session.delete(data)
            await session.commit()
            return True

    async def delete_expired(self, cutoff: datetime) -> int:
        """Commit each batch so a timeout leaves earlier deletions intact."""
        expired = LinkModel.expires_at < self._to_naive_utc(cutoff)
        batch = (
            select(LinkModel.id)
            .where(expired)
            .order_by(LinkModel.expires_at, LinkModel.id)
            .limit(_DELETE_BATCH_SIZE)
        )
        deleted = 0
        while True:
            async with self.database.session() as session:
                ids = (await session.scalars(batch)).all()
                if not ids:
                    return deleted
                # A link may have been extended since we selected its ID.
                result = await session.execute(
                    delete(LinkModel).where(LinkModel.id.in_(ids), expired)
                )
                await session.commit()
                deleted += cast(CursorResult, result).rowcount or 0

    @staticmethod
    def _to_naive_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value
        return value.astimezone(UTC).replace(tzinfo=None)
