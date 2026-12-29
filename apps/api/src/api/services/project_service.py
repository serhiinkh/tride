"""Project lifecycle + membership."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.repositories import OAuthTokenRepository
from api.slug import is_valid_project_slug, slugify_project_name
from api.services.auth_service import AuthService
from engine.dto import ProjectDTO, ProjectMemberDTO
from engine.models import Project, ProjectMember, Store
from engine.repositories.connected_source_repository import OWNER_LEFT_REASON
from engine.repositories import (
    EmbeddingStateRepository,
    ConnectedSourceRepository,
    ProjectMemberRepository,
    ProjectRepository,
    StoreRepository,
    UserRepository,
)
from engine.queues import get_queue
from engine.services import ConnectorAccessService


class ProjectNotFoundError(LookupError):
    """Raised when the project doesn't exist (or the caller isn't a member of it)."""


class MemberAlreadyExistsError(ValueError):
    """Raised when adding a member that's already part of the project."""


class AccountCreationNotAllowedError(Exception):
    """Raised when a non-admin tries to invite an email that has no account.

    Activation links are returned to the inviter (there is no email delivery),
    so whoever creates an account effectively chooses its password. Until
    sign-in uses a verified identity (D-035), only admins may create accounts.
    """


class CannotRemoveLastOwnerError(RuntimeError):
    """Raised when a removal/demotion would leave a project with zero owners."""


class ProjectSlugConflictError(ValueError):
    """Raised when a project slug is already in use."""


class InvalidProjectSlugError(ValueError):
    """Raised when a generated or explicit slug is invalid."""


class ProjectService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._projects = ProjectRepository(session)
        self._members = ProjectMemberRepository(session)
        self._oauth_tokens = OAuthTokenRepository(session)
        self._sources = ConnectedSourceRepository(session)
        self._connector_access = ConnectorAccessService(session)
        self._users = UserRepository(session)
        self._stores = StoreRepository(session)
        self._queue = get_queue()

    def create(
        self,
        *,
        owner_user_id: UUID,
        name: str,
        slug: str | None = None,
        description: str | None = None,
    ) -> ProjectDTO:
        """Creates project + owner membership + default store atomically."""
        project_slug = slug or slugify_project_name(name)
        if not is_valid_project_slug(project_slug):
            raise InvalidProjectSlugError(project_slug)
        project = Project(
            name=name,
            slug=project_slug,
            description=description,
            created_by_user_id=owner_user_id,
        )
        try:
            self._projects.add(project)
            self._session.flush()  # populate project.id for FK use below

            self._members.add(
                ProjectMember(project_id=project.id, user_id=owner_user_id, role="owner")
            )

            default_store = Store(
                project_id=project.id,
                name="Default",
                embedding_dim=EmbeddingStateRepository(self._session).vector_size(),
                is_default=True,
            )
            self._stores.add(default_store)

            self._session.commit()
        except IntegrityError as e:
            self._session.rollback()
            raise ProjectSlugConflictError(project_slug) from e
        return self._to_dto(project, role="owner")

    def list_for_user(self, user_id: UUID) -> list[ProjectDTO]:
        return [self._to_dto(p, role=role) for p, role in self._projects.list_for_user(user_id)]

    def get(self, project_id: UUID, *, requester_role: str | None = None) -> ProjectDTO:
        row = self._projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(str(project_id))
        return self._to_dto(row, role=requester_role)

    def get_by_ref(self, project_ref: str, *, requester_role: str | None = None) -> ProjectDTO:
        row = self._projects.get_by_ref(project_ref)
        if row is None:
            raise ProjectNotFoundError(project_ref)
        return self._to_dto(row, role=requester_role)

    def update(
        self,
        *,
        project_id: UUID,
        name: str | None = None,
        description: str | None = None,
        knowledge_review_interval_days: int | None = None,
        requester_role: str | None = None,
    ) -> ProjectDTO:
        row = self._projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(str(project_id))
        if name is not None:
            row.name = name
        if description is not None:
            row.description = description
        if knowledge_review_interval_days is not None:
            row.knowledge_review_interval_days = knowledge_review_interval_days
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
        access = self._connector_access.stored_access(self._sources.list_with_access(project_id))
        self._projects.delete(row)
        self._session.flush()
        # Before the commit, so a queue that is down stops the deletion instead of
        # leaving the files behind. The job waits for the commit.
        self._queue.enqueue("delete_project_files_job", {"project_id": str(project_id)})
        self._session.commit()
        self._connector_access.release(access)

    # --- members ---

    def add_member(
        self,
        *,
        project_id: UUID,
        email: str,
        role: str = "member",
        can_create_accounts: bool = False,
        sign_in_invites: bool = False,
    ) -> tuple[ProjectMemberDTO, str | None]:
        """Add `email` to the project. If no user has that email, an invitation
        is created on the fly and the new user is added with `password_hash IS
        NULL` until they activate.

        Returns `(member_dto, activation_token)` — `activation_token` is the
        raw token for a freshly-created pending user, or None if the user
        already existed (no token to surface).

        Who may create the pending user (security review S-4 stopgap and decision D-041):
        - with provider sign-in configured (`sign_in_invites`), any owner; the
          pending user has no link, and only a sign-in with that verified
          email activates it;
        - otherwise only admins (`can_create_accounts`), who get an activation
          link to hand over.
        """
        user = self._users.find_by_email(email)
        if user is None:
            same_email = self._users.find_all_by_email_ci(email)
            if len(same_email) == 1:
                user = same_email[0]
        activation_token: str | None = None
        if user is None and sign_in_invites:
            invited = AuthService(self._session).invite_for_sign_in(email=email)
            user = self._users.find_by_id(invited.id)
            assert user is not None
        if user is None:
            if not can_create_accounts:
                raise AccountCreationNotAllowedError(email)
            # New user — invite them. AuthService commits the user row, then
            # we add the membership in a separate commit. Both happen in the
            # same request so there's no observable in-between state.
            invited_dto, activation_token = AuthService(self._session).invite(email=email)
            user = self._users.find_by_id(invited_dto.id)
            assert user is not None
        try:
            self._members.add(ProjectMember(project_id=project_id, user_id=user.id, role=role))
            self._session.commit()
        except IntegrityError as e:
            self._session.rollback()
            raise MemberAlreadyExistsError(email) from e
        membership = self._members.find(project_id, user.id)
        assert membership is not None
        member_dto = ProjectMemberDTO(
            project_id=membership.project_id,
            user_id=membership.user_id,
            avatar_url=user.avatar_url,
            email=user.email,
            name=user.name,
            role=membership.role,
            added_at=membership.added_at,
            is_pending=user.activated_at is None,
        )
        return member_dto, activation_token

    def list_members(self, project_id: UUID) -> list[ProjectMemberDTO]:
        return [
            ProjectMemberDTO(
                project_id=m.project_id,
                user_id=m.user_id,
                avatar_url=u.avatar_url,
                email=u.email,
                name=u.name,
                role=m.role,
                added_at=m.added_at,
                is_pending=u.activated_at is None,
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
        # Cut off MCP agents the removed member authorized for this project.
        self._oauth_tokens.revoke_for_member(user_id=user_id, project_id=project_id)
        # Sources sync with their owner's Google credentials. Stop pulling a
        # departed member's Drive into the project and forget their credentials.
        # Synced files stay.
        access = self._connector_access.stored_access(
            self._sources.list_with_access(project_id, owner_user_id=user_id)
        )
        self._sources.pause_owned_by(
            project_id=project_id, owner_user_id=user_id, reason=OWNER_LEFT_REASON
        )
        self._session.commit()
        self._connector_access.release(access)
