from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base


class GroupConnection(Base):
    """The Google Workspace administrator's access that Tride reads groups with. It is optional
    and covers all projects. One row for each provider."""

    __tablename__ = "group_connections"

    provider: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_email: Mapped[str] = mapped_column(String(320), nullable=False)
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AccessGroup(Base):
    """A group on the sharing list of a connected file. `readable` is false for a group that
    Google does not show to the administrator, such as one of another company."""

    __tablename__ = "access_groups"

    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    readable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AccessGroupMember(Base):
    """`value` is an email for `user`. For `domain` it is a domain whose people all belong."""

    __tablename__ = "access_group_members"

    group_email: Mapped[str] = mapped_column(
        ForeignKey("access_groups.email", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[str] = mapped_column(String(320), primary_key=True)
