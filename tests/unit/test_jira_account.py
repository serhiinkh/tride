"""Admins set up Jira, and every person connects their own account."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.auth.cookie import current_user
from api.connector_consent import CONNECTOR_NONCE_COOKIE, encode_state
from api.dependencies import get_jira_provider
from api.routers import admin, jira
from engine.config import get_settings
from engine.connectors.crypto import decrypt_text
from engine.connectors.jira import JiraProvider
from engine.db import get_session
from engine.dto import UserDTO
from engine.models import (
    AppSetting,
    Card,
    CardReader,
    ConnectedAccount,
    File,
    Project,
    ProjectMember,
    TicketSource,
    User,
)
from engine.services import AppSettingsService

CLIENT_ID = "AbCdEf0123456789AbCdEf0123456789"
SECRET = "top-secret-value"
APP_URL = "/v1/admin/apps/jira"
URL = "/v1/connectors/jira"
SITE = {
    "id": "site-1",
    "name": "Example",
    "url": "https://example.atlassian.net",
    "scopes": ["read:jira-work", "read:jira-user"],
}


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


@pytest.fixture(autouse=True)
def server_configuration(monkeypatch):
    monkeypatch.setenv("CONNECTOR_TOKEN_SECRET", "test-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    for model in (
        User,
        AppSetting,
        ConnectedAccount,
        Project,
        ProjectMember,
        TicketSource,
        File,
        Card,
        CardReader,
    ):
        model.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


class Atlassian:
    def __init__(self) -> None:
        self.sites = [SITE]
        self.token_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            sent = json.loads(request.content)
            assert (sent["client_id"], sent["client_secret"]) == (CLIENT_ID, SECRET)
            tokens = {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600}
            return httpx.Response(self.token_status, json=tokens)
        if request.url.path == "/oauth/token/accessible-resources":
            return httpx.Response(200, json=self.sites)
        assert request.url.path == "/ex/jira/site-1/rest/api/3/myself"
        return httpx.Response(200, json={"accountId": "person-1", "displayName": "Ada"})


@pytest.fixture
def atlassian() -> Atlassian:
    return Atlassian()


@pytest.fixture
def person(session) -> User:
    user = User(id=uuid4(), email="ada@example.com", password_hash="x")
    session.add(user)
    session.commit()
    return user


@pytest.fixture
def client(session, atlassian, person) -> TestClient:
    app = FastAPI()
    app.include_router(admin.router)
    app.include_router(jira.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[current_user] = lambda: UserDTO.model_construct(
        id=person.id, is_admin=True
    )
    app.dependency_overrides[get_jira_provider] = lambda: JiraProvider(
        httpx.Client(transport=httpx.MockTransport(atlassian)),
        oauth_client=AppSettingsService(session).jira_client,
    )
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _save(client: TestClient, **changes: object) -> httpx.Response:
    body = {"enabled": True, "client_id": CLIENT_ID, "client_secret": SECRET, **changes}
    return client.put(APP_URL, json=body)


def _start(client: TestClient) -> str:
    answer = client.get(f"{URL}/connect")
    assert answer.headers["location"].startswith("https://auth.atlassian.com/authorize?")
    return parse_qs(urlsplit(answer.headers["location"]).query)["state"][0]


def _outcome(answer: httpx.Response) -> str:
    target = urlsplit(answer.headers["location"])
    assert target.path == "/connectors/jira/done" and not target.netloc
    query = parse_qs(target.query)
    return query.get("reason", query["status"])[0]


def _connect(client: TestClient) -> str:
    return _outcome(client.get(f"{URL}/callback", params={"code": "c", "state": _start(client)}))


def test_admin_sets_up_jira_and_never_sees_the_secret_again(client, session) -> None:
    before = client.get(APP_URL).json()
    assert before["status"] == "not_set_up"
    assert before["redirect_uri"].endswith("/v1/connectors/jira/callback")

    saved = _save(client)

    assert saved.json()["status"] == "on" and SECRET not in saved.text
    stored = session.get(AppSetting, "jira").encrypted_client_secret
    assert SECRET not in stored and decrypt_text(stored) == SECRET
    # The saved secret stays, but it does not fit another client.
    assert _save(client, client_secret=None, enabled=False).json()["status"] == "off"
    assert _save(client, client_secret=None, client_id="Z" * 32).status_code == 422
    assert _save(client, client_id="https://example.com/app").status_code == 422


def test_person_connects_and_disconnects_their_account(client, session, person) -> None:
    _save(client)

    assert _connect(client) == "connected"

    state = client.get(URL)
    assert state.json() == {
        "is_on": True,
        "status": "connected",
        "name": "Ada",
        "sites": ["Example"],
        "last_error": None,
    }
    [account] = session.scalars(select(ConnectedAccount))
    assert (account.user_id, account.external_id) == (person.id, "person-1")
    assert "refresh-1" not in account.encrypted_credentials
    assert json.loads(decrypt_text(account.encrypted_credentials))["refresh_token"] == "refresh-1"
    assert client.get(APP_URL).json()["connected_accounts"] == 1

    # Connecting again replaces the account.
    assert _connect(client) == "connected"
    assert client.get(APP_URL).json()["connected_accounts"] == 1

    # Also while Jira is off.
    _save(client, enabled=False)
    assert client.delete(URL).status_code == 204
    assert client.get(URL).json()["status"] == "not_connected"
    assert client.delete(URL).status_code == 204


def test_another_client_of_the_app_needs_a_new_sign_in(client) -> None:
    _save(client)
    _connect(client)

    _save(client, client_id="Z" * 32)

    assert client.get(URL).json()["status"] == "error"
    assert client.get(APP_URL).json()["connected_accounts"] == 0


def test_nobody_connects_while_jira_is_off(client, session) -> None:
    assert _outcome(client.get(f"{URL}/connect")) == "not_configured"
    _save(client)
    state = _start(client)
    _save(client, enabled=False)

    answer = client.get(f"{URL}/callback", params={"code": "c", "state": state})

    assert _outcome(answer) == "not_configured"
    assert session.scalars(select(ConnectedAccount)).all() == []


def test_only_the_browser_that_started_can_finish(client, session) -> None:
    """Otherwise a link could connect the attacker's Jira to somebody else, or the reverse."""
    _save(client)
    state = _start(client)
    client.cookies.clear()
    assert _outcome(client.get(f"{URL}/callback", params={"code": "c", "state": state})) == (
        "invalid_state"
    )

    client.cookies.set(CONNECTOR_NONCE_COOKIE, "other", path="/v1/connectors")
    assert _outcome(client.get(f"{URL}/callback", params={"code": "c", "state": state})) == (
        "invalid_state"
    )
    assert session.scalars(select(ConnectedAccount)).all() == []


@pytest.mark.parametrize("purpose", ["groups", None])
def test_a_google_sign_in_cannot_finish_here(client, person, purpose) -> None:
    _save(client)
    state = encode_state({"purpose": purpose, "user_id": str(person.id), "nonce": "n"})
    client.cookies.set(CONNECTOR_NONCE_COOKIE, "n", path="/v1/connectors")

    answer = client.get(f"{URL}/callback", params={"code": "c", "state": state})

    assert _outcome(answer) == "invalid_state"


def test_reasons_for_a_failed_sign_in(client, session, atlassian) -> None:
    _save(client)
    refused = {"error": "access_denied", "state": _start(client)}
    assert _outcome(client.get(f"{URL}/callback", params=refused)) == "cancelled"

    atlassian.sites = [{**SITE, "scopes": ["read:jira-user"]}]
    assert _connect(client) == "no_site"

    atlassian.token_status = 500
    assert _connect(client) == "exchange_failed"
    assert session.scalars(select(ConnectedAccount)).all() == []
