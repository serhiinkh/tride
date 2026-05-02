"""Project lifecycle + membership."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.repositories import StoreRepository
from engine.config import get_settings
from engine.dto import ProjectDTO, ProjectMemberDTO
from engine.models import Project, ProjectMember, Store
from engine.repositories import (
    ProjectMemberRepository,
    ProjectRepository,
    UserRepository,
)


class ProjectNotFoundError(LookupError):
    """Raised when the project doesn't exist (or the caller isn't a member of it)."""


class MemberEmailNotFoundError(LookupError):
    """Raised when adding a member by email and no user has that email."""


class MemberAlreadyExistsError(ValueError):
    """Raised when adding a member that's already part of the project."""


class CannotRemoveLastOwnerError(RuntimeError):
    """Raised when a removal/demotion would leave a project with zero owners."""


class ProjectService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._projects = ProjectRepository(session)
        self._members = ProjectMemberRepository(session)
        self._users = UserRepository(session)
        self._stores = StoreRepository(session)

    def create(
        self, *, owner_user_id: UUID, name: str, description: str | None = None
    ) -> ProjectDTO:
        """Creates project + owner membership + default store atomically."""
        project = Project(
            name=name, description=description, created_by_user_id=owner_user_id
        )
        self._projects.add(project)
        self._session.flush()  # populate project.id for FK use below

        self._members.add(
            ProjectMember(project_id=project.id, user_id=owner_user_id, role="owner")
        )

        default_store = Store(
            project_id=project.id,
            name="Default",
            embedding_dim=get_settings().embedding_dim,
            is_default=True,
        )
        self._stores.add(default_store)

        self._session.commit()
        return self._to_dto(project, role="owner")

    def list_for_user(self, user_id: UUID) -> list[ProjectDTO]:
        return [
            self._to_dto(p, role=role)
            for p, role in self._projects.list_for_user(user_id)
        ]

    def get(self, project_id: UUID, *, requester_role: str | None = None) -> ProjectDTO:
        row = self._projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(str(project_id))
        return self._to_dto(row, role=requester_role)

    def update(
        self,
        *,
        project_id: UUID,
        name: str | None = None,
        description: str | None = None,
        requester_role: str | None = None,
    ) -> ProjectDTO:
        row = self._projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(str(project_id))
        if name is not None:
            row.name = name
        if description is not None:
            row.description = description
        self._session.commit()
        return self._to_dto(row, role=requester_role)

    @staticmethod
    def _to_dto(project: Project, *, role: str | None) -> ProjectDTO:
        dto = ProjectDTO.model_validate(project)
        dto.your_role = role
        return dto

    def delete(self, project_id: UUID) -> None:
        row = self._projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(str(project_id))
        self._projects.delete(row)
        self._session.commit()

    # --- members ---

    def add_member(
        self, *, project_id: UUID, email: str, role: str = "member"
    ) -> ProjectMemberDTO:
        user = self._users.find_by_email(email)
        if user is None:
            raise MemberEmailNotFoundError(email)
        try:
            self._members.add(
                ProjectMember(project_id=project_id, user_id=user.id, role=role)
            )
            self._session.commit()
        except IntegrityError as e:
            self._session.rollback()
            raise MemberAlreadyExistsError(email) from e
        membership = self._members.find(project_id, user.id)
        assert membership is not None
        return ProjectMemberDTO(
            project_id=membership.project_id,
            user_id=membership.user_id,
            email=user.email,
            name=user.name,
            role=membership.role,
            added_at=membership.added_at,
        )

    def list_members(self, project_id: UUID) -> list[ProjectMemberDTO]:
        return [
            ProjectMemberDTO(
                project_id=m.project_id,
                user_id=m.user_id,
                email=u.email,
                name=u.name,
                role=m.role,
                added_at=m.added_at,
            )
            for m, u in self._members.list_by_project(project_id)
        ]

    def remove_member(self, *, project_id: UUID, user_id: UUID) -> None:
        membership = self._members.find(project_id, user_id)
        if membership is None:
            return  # idempotent
        if membership.role == "owner":
            # Lock owner rows in the same transaction so two parallel removals
            # can't both pass and leave the project ownerless.
            owners = self._members.count_owners(project_id, lock=True)
            if owners <= 1:
                raise CannotRemoveLastOwnerError(str(project_id))
        self._members.delete(membership)
        self._session.commit()
