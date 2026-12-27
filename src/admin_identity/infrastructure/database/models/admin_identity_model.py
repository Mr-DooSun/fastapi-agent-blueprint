from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, String, UniqueConstraint, false, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, TypeDecorator

from src._core.infrastructure.persistence.rdb.database import Base
from src.admin_identity.domain.dtos.admin_identity_dto import is_permission_list


class _TolerantJSON(TypeDecorator):
    """JSON whose undecodable text loads as that text instead of raising (#516).

    SQLite stores any text in a JSON column, and an error while decoding one row
    fails the whole query. ``process_result_value`` runs only after the decoding,
    so the decoder itself is wrapped.
    """

    impl = JSON
    cache_ok = True
    should_evaluate_none = True  # as JSON does; TypeDecorator does not pass it on

    def result_processor(self, dialect: Any, coltype: Any) -> Any:
        decode = super().result_processor(dialect, coltype)
        if decode is None:
            return None

        def process(value: Any) -> Any:
            try:
                return decode(value)
            except (ValueError, RecursionError):
                return value

        return process


class AdminIdentityModel(Base):
    __tablename__ = "admin_identity"
    __table_args__ = (
        UniqueConstraint("username", name="uq_admin_identity_username"),
        UniqueConstraint("email", name="uq_admin_identity_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(20), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    # Not MutableList: that one raises while loading a row whose value is not a list
    # (#516). A change must therefore assign a new list.
    permissions: Mapped[list | None] = mapped_column(
        _TolerantJSON, nullable=True, default=list
    )
    password_temporary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_bootstrap_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), nullable=True
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=True
    )

    @property
    def permissions_malformed(self) -> bool:
        return self.permissions is not None and not is_permission_list(self.permissions)
