from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from engine.models.base import Base, now_column


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    # Nullable because admin-invited users exist before they pick a password.
    # `activated_at IS NOT NULL` is the gate for "can log in".
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    avatar_version: Mapped[str | None] = mapped_column(String(32), nullable=True)

    created_at: Mapped[datetime] = now_column()

    # Invitation flow. Only the SHA-256 hex digest of the opaque token is stored
    # (`activation_token_hash`); presence implies a pending invite. Cleared on
    # activation.
    #
    # Deprecated: `activation_token` held the raw token before migration 0028,
    # which hashed and cleared existing values. It is kept for compatibility
    # (additive-only schema evolution) and is only read as a fallback for tokens
    # written by an older app version during a rolling deploy. New code never
    # writes it.
    activation_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activation_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activation_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),)

    @property
    def avatar_url(self) -> str | None:
        if not self.avatar_version:
            return None
        return f"/v1/users/{self.id}/avatar/{self.avatar_version}"
