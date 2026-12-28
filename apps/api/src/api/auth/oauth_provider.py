from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.auth.agent_clients import built_in_agent_client
from engine.config import get_settings
from engine.db import get_sessionmaker
from engine.models import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthRefreshToken,
    Project,
    User,
)
from engine.repositories import ProjectMemberRepository, ProjectRepository

MCP_READ_SCOPES = ["search:read", "files:read"]
MCP_SCOPES = [*MCP_READ_SCOPES, "files:write"]
ACCESS_TOKEN_SECONDS = 60 * 60
AUTH_CODE_SECONDS = 5 * 60
AUTH_REQUEST_SECONDS = 10 * 60
REFRESH_TOKEN_SECONDS = 60 * 60 * 24 * 30


class TrideAuthorizationCode(AuthorizationCode):
    user_id: UUID
    project_id: UUID


class TrideRefreshToken(RefreshToken):
    user_id: UUID
    project_id: UUID
    resource: str | None = None


class TrideAccessToken(AccessToken):
    user_id: UUID
    project_id: UUID


@dataclass(frozen=True)
class OAuthClientDTO:
    client_id: str
    client_name: str


@dataclass(frozen=True)
class OAuthProjectDTO:
    id: UUID
    slug: str
    name: str
    role: str


@dataclass(frozen=True)
class OAuthConsentRequestDTO:
    id: UUID
    client: OAuthClientDTO
    scopes: list[str]
    projects: list[OAuthProjectDTO]
    expires_at: datetime


@dataclass(frozen=True)
class OAuthRedirectDTO:
    redirect_url: str


@dataclass(frozen=True)
class OAuthConnectedAppDTO:
    id: UUID
    client_id: str
    client_name: str
    project_id: UUID
    project_slug: str
    project_name: str
    scopes: list[str]
    granted_at: datetime
    expires_at: datetime
    last_used_at: datetime | None


class OAuthRequestNotFoundError(LookupError):
    pass


class OAuthProjectNotAllowedError(PermissionError):
    pass


class OAuthScopesNotAllowedError(ValueError):
    pass


class TrideOAuthProvider(
    OAuthAuthorizationServerProvider[
        TrideAuthorizationCode,
        TrideRefreshToken,
        TrideAccessToken,
    ]
):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        built_in = built_in_agent_client(client_id, MCP_SCOPES)
        if built_in is not None:
            return built_in
        with get_sessionmaker()() as session:
            row = session.get(OAuthClient, client_id)
            if row is None:
                return None
            data = _client_metadata_with_supported_scopes(row.client_metadata)
            data["client_id"] = row.client_id
            data["client_secret"] = row.client_secret
            data["client_secret_expires_at"] = row.client_secret_expires_at
            return OAuthClientInformationFull.model_validate(data)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if client_info.client_id is None:
            raise ValueError("client_id is required")
        with get_sessionmaker()() as session:
            metadata = _client_metadata_with_supported_scopes(client_info.model_dump(mode="json"))
            row = OAuthClient(
                client_id=client_info.client_id,
                client_secret=client_info.client_secret,
                client_secret_expires_at=client_info.client_secret_expires_at,
                client_metadata=metadata,
            )
            session.merge(row)
            session.commit()

    async def authorize(
        self,
        client: OAuthClientInformationFull,
        params: AuthorizationParams,
    ) -> str:
        if client.client_id is None:
            raise ValueError("client_id is required")
        now = _now()
        with get_sessionmaker()() as session:
            _save_built_in_client(session, client.client_id)
            request = OAuthAuthorizationRequest(
                client_id=client.client_id,
                scopes=params.scopes or MCP_READ_SCOPES,
                code_challenge=params.code_challenge,
                redirect_uri=str(params.redirect_uri),
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                state=params.state,
                resource=params.resource,
                expires_at=now + timedelta(seconds=AUTH_REQUEST_SECONDS),
            )
            session.add(request)
            session.commit()
            request_id = request.id
        return f"{get_settings().web_base_url.rstrip('/')}/oauth/consent/{request_id}"

    async def load_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: str,
    ) -> TrideAuthorizationCode | None:
        if client.client_id is None:
            return None
        with get_sessionmaker()() as session:
            row = session.scalars(
                select(OAuthAuthorizationCode).where(
                    OAuthAuthorizationCode.code_hash == _hash(authorization_code),
                    OAuthAuthorizationCode.client_id == client.client_id,
                    OAuthAuthorizationCode.consumed_at.is_(None),
                )
            ).first()
            if row is None or _as_aware(row.expires_at) <= _now():
                return None
            return _code_model(row, authorization_code)

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: TrideAuthorizationCode,
    ) -> OAuthToken:
        with get_sessionmaker()() as session:
            row = session.scalars(
                select(OAuthAuthorizationCode).where(
                    OAuthAuthorizationCode.code_hash == _hash(authorization_code.code),
                    OAuthAuthorizationCode.client_id == client.client_id,
                    OAuthAuthorizationCode.consumed_at.is_(None),
                )
            ).first()
            if row is None or _as_aware(row.expires_at) <= _now():
                raise TokenError("invalid_grant", "authorization code is invalid or expired")
            row.consumed_at = _now()
            token = _issue_token_pair(
                session,
                client_id=authorization_code.client_id,
                user_id=authorization_code.user_id,
                project_id=authorization_code.project_id,
                scopes=authorization_code.scopes,
                resource=authorization_code.resource,
            )
            session.commit()
            return token

    async def load_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: str,
    ) -> TrideRefreshToken | None:
        if client.client_id is None:
            return None
        with get_sessionmaker()() as session:
            row = session.scalars(
                select(OAuthRefreshToken).where(
                    OAuthRefreshToken.token_hash == _hash(refresh_token),
                    OAuthRefreshToken.client_id == client.client_id,
                    OAuthRefreshToken.revoked_at.is_(None),
                )
            ).first()
            if row is None or _as_aware(row.expires_at) <= _now():
                return None
            if not _is_member(session, row.user_id, row.project_id):
                return None
            return TrideRefreshToken(
                token=refresh_token,
                client_id=row.client_id,
                scopes=row.scopes,
                expires_at=int(_as_aware(row.expires_at).timestamp()),
                user_id=row.user_id,
                project_id=row.project_id,
                resource=row.resource,
            )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: TrideRefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        with get_sessionmaker()() as session:
            _lock_tokens(session, refresh_token.user_id)
            row = session.scalars(
                select(OAuthRefreshToken).where(
                    OAuthRefreshToken.token_hash == _hash(refresh_token.token),
                    OAuthRefreshToken.client_id == client.client_id,
                    OAuthRefreshToken.revoked_at.is_(None),
                )
            ).first()
            if row is None or _as_aware(row.expires_at) <= _now():
                raise TokenError("invalid_grant", "refresh token is invalid or expired")
            if not _is_member(session, row.user_id, row.project_id):
                row.revoked_at = _now()
                session.commit()
                raise TokenError("invalid_grant", "user is no longer a project member")
            row.revoked_at = _now()
            token = _issue_token_pair(
                session,
                client_id=refresh_token.client_id,
                user_id=refresh_token.user_id,
                project_id=refresh_token.project_id,
                scopes=scopes,
                resource=refresh_token.resource,
                grant_id=_grant_id(row),
                granted_at=_granted_at(row),
            )
            row.replaced_by_hash = _hash(token.refresh_token or "")
            session.commit()
            return token

    async def load_access_token(self, token: str) -> TrideAccessToken | None:
        with get_sessionmaker()() as session:
            row = session.scalars(
                select(OAuthAccessToken).where(
                    OAuthAccessToken.token_hash == _hash(token),
                    OAuthAccessToken.revoked_at.is_(None),
                )
            ).first()
            if row is None or _as_aware(row.expires_at) <= _now():
                return None
            if not _is_member(session, row.user_id, row.project_id):
                return None
            row.last_used_at = _now()
            session.commit()
            return TrideAccessToken(
                token=token,
                client_id=row.client_id,
                scopes=row.scopes,
                expires_at=int(_as_aware(row.expires_at).timestamp()),
                resource=row.resource,
                user_id=row.user_id,
                project_id=row.project_id,
            )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        table: type[OAuthAccessToken] | type[OAuthRefreshToken]
        table = OAuthRefreshToken if isinstance(token, RefreshToken) else OAuthAccessToken
        with get_sessionmaker()() as session:
            row = session.scalars(
                select(table).where(table.token_hash == _hash(token.token))
            ).first()
            if row is not None and row.revoked_at is None:
                row.revoked_at = _now()
                session.commit()


def _save_built_in_client(session: Session, client_id: str) -> None:
    """Requests, tokens and the history refer to a stored client."""
    client = built_in_agent_client(client_id, MCP_SCOPES)
    if client is None or session.get(OAuthClient, client_id) is not None:
        return
    try:
        with session.begin_nested():
            session.add(
                OAuthClient(client_id=client_id, client_metadata=client.model_dump(mode="json"))
            )
    except IntegrityError:
        # Another request saved it at the same moment.
        pass


class OAuthConnectedAppService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list(self, user_id: UUID) -> list[OAuthConnectedAppDTO]:
        now = _now()
        refresh_rows = self._session.execute(
            select(OAuthRefreshToken, OAuthClient, Project)
            .join(OAuthClient, OAuthClient.client_id == OAuthRefreshToken.client_id)
            .join(Project, Project.id == OAuthRefreshToken.project_id)
            .where(
                OAuthRefreshToken.user_id == user_id,
                OAuthRefreshToken.revoked_at.is_(None),
                OAuthRefreshToken.expires_at > now,
            )
            .order_by(OAuthRefreshToken.created_at.desc())
        ).all()

        access_rows = self._session.scalars(
            select(OAuthAccessToken).where(
                OAuthAccessToken.user_id == user_id,
                OAuthAccessToken.last_used_at.is_not(None),
            )
        ).all()

        # A renewal ends the old refresh token, so each active one is a separate approval.
        grants = [
            OAuthConnectedAppDTO(
                id=_grant_id(refresh),
                client_id=client.client_id,
                client_name=client.client_metadata.get("client_name") or client.client_id,
                project_id=project.id,
                project_slug=project.slug,
                project_name=project.name,
                scopes=refresh.scopes,
                granted_at=_granted_at(refresh),
                expires_at=_as_aware(refresh.expires_at),
                last_used_at=max(
                    (
                        _as_aware(access.last_used_at)
                        for access in access_rows
                        if _belongs(access, refresh)
                        # Older access tokens only show their permissions.
                        and (access.grant_id or set(access.scopes) == set(refresh.scopes))
                    ),
                    default=None,
                ),
            )
            for refresh, client, project in refresh_rows
        ]
        return sorted(grants, key=lambda app: app.granted_at, reverse=True)

    def revoke_grant(self, user_id: UUID, grant_id: UUID) -> None:
        """End one approval. Other approvals of the same agent keep working."""
        _lock_tokens(self._session, user_id)
        active = self._session.scalars(
            select(OAuthRefreshToken).where(
                OAuthRefreshToken.user_id == user_id, OAuthRefreshToken.revoked_at.is_(None)
            )
        ).all()
        refresh_rows = [row for row in active if _grant_id(row) == grant_id]
        if not refresh_rows:
            raise OAuthRequestNotFoundError(str(grant_id))
        access_rows = self._session.scalars(
            select(OAuthAccessToken).where(
                OAuthAccessToken.user_id == user_id,
                OAuthAccessToken.revoked_at.is_(None),
            )
        ).all()
        now = _now()
        for refresh in refresh_rows:
            refresh.revoked_at = now
            for access in access_rows:
                if _belongs(access, refresh):
                    access.revoked_at = now
        self._session.commit()

    def revoke(self, user_id: UUID, client_id: str, project_id: UUID) -> None:
        """End every approval of this agent for the project."""
        _lock_tokens(self._session, user_id)
        now = _now()
        refresh_rows = self._session.scalars(
            select(OAuthRefreshToken).where(
                OAuthRefreshToken.user_id == user_id,
                OAuthRefreshToken.client_id == client_id,
                OAuthRefreshToken.project_id == project_id,
                OAuthRefreshToken.revoked_at.is_(None),
            )
        ).all()
        access_rows = self._session.scalars(
            select(OAuthAccessToken).where(
                OAuthAccessToken.user_id == user_id,
                OAuthAccessToken.client_id == client_id,
                OAuthAccessToken.project_id == project_id,
                OAuthAccessToken.revoked_at.is_(None),
            )
        ).all()
        if not refresh_rows and not access_rows:
            raise OAuthRequestNotFoundError(client_id)
        for row in [*refresh_rows, *access_rows]:
            row.revoked_at = now
        self._session.commit()


def _lock_tokens(session: Session, user_id: UUID) -> None:
    """Renewing and revoking wait for each other, so a revoke never misses a new token."""
    session.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def _belongs(access: OAuthAccessToken, refresh: OAuthRefreshToken) -> bool:
    """An access token from before migration 0037 could come from any approval of this agent.
    Ending it as well is safe, because another approval gets a new one by itself."""
    if access.grant_id is not None:
        return access.grant_id == _grant_id(refresh)
    return access.client_id == refresh.client_id and access.project_id == refresh.project_id


class OAuthConsentService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_request(self, request_id: UUID, user_id: UUID) -> OAuthConsentRequestDTO:
        request = self._load_request(request_id)
        client = self._session.get(OAuthClient, request.client_id)
        if client is None:
            raise OAuthRequestNotFoundError(str(request_id))
        projects = [
            OAuthProjectDTO(id=p.id, slug=p.slug, name=p.name, role=role)
            for p, role in ProjectRepository(self._session).list_for_user(user_id)
        ]
        data = client.client_metadata
        return OAuthConsentRequestDTO(
            id=request.id,
            client=OAuthClientDTO(
                client_id=client.client_id,
                client_name=data.get("client_name") or client.client_id,
            ),
            scopes=request.scopes,
            projects=projects,
            expires_at=request.expires_at,
        )

    def approve(
        self,
        request_id: UUID,
        user_id: UUID,
        project_id: UUID,
        scopes: list[str] | None = None,
    ) -> OAuthRedirectDTO:
        """`scopes` can only take permissions away from what the agent asked for."""
        request = self._load_request(request_id, for_update=True)
        granted = [s for s in request.scopes if scopes is None or s in scopes]
        if scopes is not None and (not granted or not set(scopes) <= set(request.scopes)):
            raise OAuthScopesNotAllowedError(", ".join(scopes))
        membership = ProjectMemberRepository(self._session).find(project_id, user_id)
        if membership is None:
            raise OAuthProjectNotAllowedError(str(project_id))
        code = secrets.token_urlsafe(32)
        request.completed_at = _now()
        self._session.add(
            OAuthAuthorizationCode(
                code_hash=_hash(code),
                client_id=request.client_id,
                user_id=user_id,
                project_id=project_id,
                scopes=granted,
                code_challenge=request.code_challenge,
                redirect_uri=request.redirect_uri,
                redirect_uri_provided_explicitly=request.redirect_uri_provided_explicitly,
                resource=request.resource,
                expires_at=_now() + timedelta(seconds=AUTH_CODE_SECONDS),
            )
        )
        self._session.commit()
        return OAuthRedirectDTO(
            construct_redirect_uri(request.redirect_uri, code=code, state=request.state)
        )

    def deny(self, request_id: UUID) -> OAuthRedirectDTO:
        request = self._load_request(request_id, for_update=True)
        request.completed_at = _now()
        self._session.commit()
        return OAuthRedirectDTO(
            construct_redirect_uri(
                request.redirect_uri,
                error="access_denied",
                error_description="User denied MCP access",
                state=request.state,
            )
        )

    def _load_request(
        self,
        request_id: UUID,
        *,
        for_update: bool = False,
    ) -> OAuthAuthorizationRequest:
        stmt = select(OAuthAuthorizationRequest).where(
            OAuthAuthorizationRequest.id == request_id,
            OAuthAuthorizationRequest.completed_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        request = self._session.scalars(stmt).first()
        if request is None or _as_aware(request.expires_at) <= _now():
            raise OAuthRequestNotFoundError(str(request_id))
        return request


def _issue_token_pair(
    session: Session,
    *,
    client_id: str,
    user_id: UUID,
    project_id: UUID,
    scopes: list[str],
    resource: str | None,
    grant_id: UUID | None = None,
    granted_at: datetime | None = None,
) -> OAuthToken:
    """A renewal passes the grant it continues. Without one, this is a new approval."""
    now = _now()
    grant_id = grant_id or uuid4()
    access_token = secrets.token_urlsafe(32)
    refresh_token = secrets.token_urlsafe(32)
    session.add(
        OAuthAccessToken(
            token_hash=_hash(access_token),
            client_id=client_id,
            user_id=user_id,
            project_id=project_id,
            grant_id=grant_id,
            scopes=scopes,
            resource=resource,
            expires_at=now + timedelta(seconds=ACCESS_TOKEN_SECONDS),
        )
    )
    session.add(
        OAuthRefreshToken(
            token_hash=_hash(refresh_token),
            client_id=client_id,
            user_id=user_id,
            project_id=project_id,
            grant_id=grant_id,
            scopes=scopes,
            resource=resource,
            granted_at=granted_at or now,
            expires_at=now + timedelta(seconds=REFRESH_TOKEN_SECONDS),
        )
    )
    return OAuthToken(
        access_token=access_token,
        expires_in=ACCESS_TOKEN_SECONDS,
        scope=" ".join(scopes),
        refresh_token=refresh_token,
    )


def _grant_id(row: OAuthRefreshToken) -> UUID:
    """A token from before migration 0037 starts its grant with its own ID."""
    return row.grant_id or row.id


def _granted_at(row: OAuthRefreshToken) -> datetime:
    return _as_aware(row.granted_at or row.created_at)


def _code_model(row: OAuthAuthorizationCode, raw_code: str) -> TrideAuthorizationCode:
    return TrideAuthorizationCode(
        code=raw_code,
        scopes=row.scopes,
        expires_at=_as_aware(row.expires_at).timestamp(),
        client_id=row.client_id,
        code_challenge=row.code_challenge,
        redirect_uri=AnyUrl(row.redirect_uri),
        redirect_uri_provided_explicitly=row.redirect_uri_provided_explicitly,
        resource=row.resource,
        user_id=row.user_id,
        project_id=row.project_id,
    )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _client_metadata_with_supported_scopes(metadata: dict[str, Any]) -> dict[str, Any]:
    data = dict(metadata)
    registered = data.get("scope")
    scopes = registered.split() if isinstance(registered, str) and registered else []
    merged = [*scopes, *(scope for scope in MCP_SCOPES if scope not in scopes)]
    data["scope"] = " ".join(merged)
    return data


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _is_member(session: Session, user_id: UUID, project_id: UUID) -> bool:
    """Tokens are bound to one project. Re-check membership on every use so
    removing a member also cuts off agents they authorized earlier."""
    return ProjectMemberRepository(session).find(project_id, user_id) is not None
