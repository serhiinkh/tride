from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr


class UserDTO(BaseModel):
    """Public representation of a user. Never includes password_hash."""

    model_config = ConfigDict(from_attributes=True)

    avatar_url: str | None = None

    id: UUID
    email: EmailStr
    name: str | None
    is_admin: bool
    created_at: datetime
