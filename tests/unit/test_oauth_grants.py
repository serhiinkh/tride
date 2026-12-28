"""Approvals of an agent: what a person allows, and ending one of them."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.auth import oauth_provider
from api.auth.oauth_provider import (
    MCP_READ_SCOPES,
    MCP_SCOPES,
    OAuthConnectedAppService,
    OAuthConsentService,
    OAuthRequestNotFoundError,
    OAuthScopesNotAllowedError,
    TrideOAuthProvider,
)
from engine.models import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthAuthorizationRequest,
    OAuthClient,
    OAuthRefreshToken,
    Project,
    ProjectMember,
    User,
)

CLIENT = SimpleNamespace(client_id="tride-codex")
TABLES = (
    User,
    Project,
    ProjectMember,
    OAuthClient,
    OAuthAuthorizationRequest,
    OAuthAuthorizationCode,
    OAuthAccessToken,
    OAuthRefreshToken,
)


class Agent:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.user = User(email="anna@example.com", name="Anna")
        session.add(self.user)
        session.flush()
        self.project = Project(name="Tride", slug="tride", created_by_user_id=self.user.id)
        session.add(self.project)
        session.flush()
        session.add(ProjectMember(project_id=self.project.id, user_id=self.user.id, role="owner"))
        session.add(OAuthClient(client_id="tride-codex", client_metadata={"client_name": "Codex"}))
        session.commit()
        self.apps = OAuthConnectedAppService(session)

    def ask(self, scopes: list[str] = MCP_SCOPES) -> UUID:
        request = OAuthAuthorizationRequest(
            client_id="tride-codex",
            scopes=scopes,
            code_challenge="challenge",
            redirect_uri="http://127.0.0.1:1234/callback",
            redirect_uri_provided_explicitly=True,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        self.session.add(request)
        self.session.commit()
        return request.id

    def approve(self, scopes: list[str] | None = None, asked: list[str] = MCP_SCOPES):
        """The tokens an agent gets after a person approved."""
        redirect = OAuthConsentService(self.session).approve(
            self.ask(asked), self.user.id, self.project.id, scopes
        )
        raw = redirect.redirect_url.split("code=")[1].split("&")[0]
        provider = TrideOAuthProvider()
        code = asyncio.run(provider.load_authorization_code(CLIENT, raw))
        assert code is not None
        return asyncio.run(provider.exchange_authorization_code(CLIENT, code))

    def renew(self, tokens):
        provider = TrideOAuthProvider()
        refresh = asyncio.run(provider.load_refresh_token(CLIENT, tokens.refresh_token))
        assert refresh is not None
        return asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, refresh.scopes))

    def works(self, tokens) -> bool:
        provider = TrideOAuthProvider()
        access = asyncio.run(provider.load_access_token(tokens.access_token))
        refresh = asyncio.run(provider.load_refresh_token(CLIENT, tokens.refresh_token))
        assert (access is None) == (refresh is None)
        return access is not None


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> Iterator[Agent]:
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    User.metadata.create_all(engine, tables=[model.__table__ for model in TABLES])
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(oauth_provider, "get_sessionmaker", lambda: sessions)
    with sessions() as session:
        yield Agent(session)


def test_a_person_can_give_less_than_the_agent_asks_for(agent: Agent) -> None:
    assert agent.approve(MCP_READ_SCOPES).scope == "search:read files:read"
    assert agent.approve(MCP_SCOPES).scope == "search:read files:read files:write"
    # A web app from before this change sends no scopes.
    assert agent.approve(None).scope == "search:read files:read files:write"


@pytest.mark.parametrize("scopes", [[], MCP_SCOPES, ["admin"]])
def test_a_person_cannot_give_more_or_nothing(agent: Agent, scopes: list[str]) -> None:
    with pytest.raises(OAuthScopesNotAllowedError):
        agent.approve(scopes, asked=MCP_READ_SCOPES)


def test_each_approval_is_shown_and_ended_on_its_own(agent: Agent) -> None:
    write, read = agent.approve(MCP_SCOPES), agent.approve(MCP_READ_SCOPES)
    assert agent.works(write) and agent.works(read)

    apps = agent.apps.list(agent.user.id)
    assert [app.scopes for app in apps] == [MCP_READ_SCOPES, MCP_SCOPES]
    assert all(app.last_used_at for app in apps)

    agent.apps.revoke_grant(agent.user.id, apps[1].id)
    assert not agent.works(write)
    assert agent.works(read)
    assert [app.id for app in agent.apps.list(agent.user.id)] == [apps[0].id]


def test_an_approval_stays_the_same_after_a_renewal(agent: Agent) -> None:
    tokens = agent.approve(MCP_READ_SCOPES)
    before = agent.apps.list(agent.user.id)
    renewed = agent.renew(agent.renew(tokens))
    after = agent.apps.list(agent.user.id)
    assert [(app.id, app.granted_at, app.scopes) for app in after] == [
        (app.id, app.granted_at, app.scopes) for app in before
    ]
    agent.apps.revoke_grant(agent.user.id, before[0].id)
    assert not agent.works(renewed)


def test_tokens_from_before_the_migration_can_be_renewed_and_ended(agent: Agent) -> None:
    write, read = agent.approve(MCP_SCOPES), agent.approve(MCP_READ_SCOPES)
    for model in (OAuthAccessToken, OAuthRefreshToken):
        for row in agent.session.scalars(select(model)):
            row.grant_id = None
    agent.session.commit()

    read_app, write_app = agent.apps.list(agent.user.id)
    renewed = agent.renew(read)
    assert read_app.id in {app.id for app in agent.apps.list(agent.user.id)}

    agent.apps.revoke_grant(agent.user.id, write_app.id)
    assert not agent.works(write)
    assert agent.works(renewed)


def test_another_person_cannot_end_an_approval(agent: Agent) -> None:
    tokens = agent.approve(MCP_READ_SCOPES)
    (app,) = agent.apps.list(agent.user.id)
    with pytest.raises(OAuthRequestNotFoundError):
        agent.apps.revoke_grant(uuid4(), app.id)
    assert agent.works(tokens)
