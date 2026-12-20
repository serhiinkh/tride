from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ProjectDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    avatar_url: str | None = None

    id: UUID
    name: str
    slug: str
    description: str | None
    created_by_user_id: UUID
    knowledge_review_interval_days: int
    knowledge_review_last_run_at: datetime | None
    created_at: datetime
    # The role of the user who fetched this project. Set by the service layer
    # when the requester's membership is known. None when constructed outside
    # a request context.
    your_role: str | None = None


class ProjectMemberDTO(BaseModel):
    """A project member, joined with their user info for API responses."""

    model_config = ConfigDict(from_attributes=True)

    avatar_url: str | None = None

    project_id: UUID
    user_id: UUID
    email: str
    name: str | None
    role: str
    added_at: datetime
    # True iff the user hasn't activated their account yet (admin invited them
    # but they haven't followed the activation link to set a password).
    is_pending: bool = False
