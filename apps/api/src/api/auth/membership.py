"""Project-membership dependency for cookie-authenticated routes.

`require_project_member()` is a FastAPI dependency factory: it returns a callable
that resolves `project_id` from the path, the user from the cookie, looks up
membership, and either returns a `MemberContext` or raises 404/403.

Usage:
    router = APIRouter(
        prefix="/v1/projects/{project_id}/files",
        dependencies=[Depends(require_project_member())],
    )

    @router.delete("/{project_id}", dependencies=[Depends(require_project_member(Role.owner))])
    def delete_project(...): ...
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from uuid import UUID

from fastapi import Depends, HTTPException, status

from api.auth.cookie import current_user
from api.auth.project_ref import resolve_project_ref_or_404
from api.dependencies import DbSession, get_project_member_repository, get_project_repository
from engine.dto import UserDTO
from engine.readers import Reader, read_as
from engine.repositories import ProjectMemberRepository, ProjectRepository


class Role(str, Enum):
    owner = "owner"
    member = "member"


@dataclass
class MemberContext:
    user: UserDTO
    project_id: UUID
    role: Role


def require_project_member(*allowed_roles: Role):
    """Returns a FastAPI dependency that requires the caller to be a member of
    the project (and have one of `allowed_roles`, default: any role)."""
    if not allowed_roles:
        allowed_roles = (Role.owner, Role.member)

    def _dep(
        project_id: str,
        session: DbSession,
        user: UserDTO = Depends(current_user),
        members: ProjectMemberRepository = Depends(get_project_member_repository),
        projects: ProjectRepository = Depends(get_project_repository),
    ) -> MemberContext:
        project = resolve_project_ref_or_404(project_id, projects)
        membership = members.find(project.id, user.id)
        if membership is None:
            # 404 (not 403) so we don't leak whether the project exists at all
            raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
        try:
            role = Role(membership.role)
        except ValueError:
            # data integrity issue — treat as 403
            raise HTTPException(status.HTTP_403_FORBIDDEN, "unknown role")
        if role not in allowed_roles:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"requires role: {[r.value for r in allowed_roles]}",
            )
        read_as(session, Reader(user.id, project.id))
        return MemberContext(user=user, project_id=project.id, role=role)

    return _dep
