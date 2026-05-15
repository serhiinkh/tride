"""Owner-managed project token lifecycle."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from engine.auth.project_tokens import (
    display_prefix,
    generate_project_token,
    hash_project_token,
)
from engine.models import ProjectToken
from engine.repositories import ProjectTokenRepository

PROJECT_TOKEN_SCOPES = frozenset({"search:read", "files:read"})


class ProjectTokenNotFoundError(LookupError):
    """Raised when a token doesn't belong to the requested project."""


class InvalidProjectTokenScopesError(ValueError):
    """Raised when a token create request contains unsupported scopes."""


class ProjectTokenDTO:
    def __init__(self, token: ProjectToken, *, raw_token: str | None = None) -> None:
        self.id = token.id
        self.project_id = token.project_id
        self.created_by_user_id = token.created_by_user_id
        self.name = token.name
        self.token_prefix = token.token_prefix
        self.scopes = token.scopes
        self.created_at = token.created_at
        self.expires_at = token.expires_at
        self.revoked_at = token.revoked_at
        self.last_used_at = token.last_used_at
        self.token = raw_token


class ProjectTokenService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._tokens = ProjectTokenRepository(session)

    def create(
        self,
        *,
        project_id: UUID,
        created_by_user_id: UUID,
        name: str,
        scopes: list[str],
        expires_at: datetime | None = None,
    ) -> ProjectTokenDTO:
        normalized_scopes = _normalize_scopes(scopes)
        for attempt in range(2):
            raw_token = generate_project_token()
            row = ProjectToken(
                project_id=project_id,
                created_by_user_id=created_by_user_id,
                name=name,
                token_hash=hash_project_token(raw_token),
                token_prefix=display_prefix(raw_token),
                scopes=normalized_scopes,
                expires_at=expires_at,
            )
            self._tokens.add(row)
            try:
                self._session.commit()
            except IntegrityError:
                self._session.rollback()
                if attempt == 1:
                    raise
                continue
            return ProjectTokenDTO(row, raw_token=raw_token)
        raise RuntimeError("unreachable token generation state")

    def list(self, project_id: UUID) -> list[ProjectTokenDTO]:
        return [ProjectTokenDTO(t) for t in self._tokens.list_by_project(project_id)]

    def revoke(self, *, project_id: UUID, token_id: UUID) -> None:
        row = self._tokens.get(project_id, token_id)
        if row is None:
            raise ProjectTokenNotFoundError(str(token_id))
        if row.revoked_at is None:
            row.revoked_at = datetime.now(timezone.utc)
            self._session.commit()


def _normalize_scopes(scopes: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for scope in scopes:
        value = scope.strip()
        if value not in PROJECT_TOKEN_SCOPES:
            raise InvalidProjectTokenScopesError(value)
        if value not in seen:
            seen.add(value)
            normalized.append(value)
    if not normalized:
        raise InvalidProjectTokenScopesError("at least one scope is required")
    return normalized
