"""Without a database, people and agents get a clear answer."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from api import main
from api.auth import oauth_provider
from api.dependencies import get_session
from engine.config import get_settings
from engine.db import DatabaseUnavailableError

ANSWER = {
    "code": "tride_unavailable",
    "detail": "Tride is temporarily unavailable. Try again later.",
}


def no_database() -> None:
    raise DatabaseUnavailableError("stopped")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "check_embedding_setup", lambda: None)
    monkeypatch.setattr(oauth_provider, "get_sessionmaker", lambda: no_database)
    app = main.create_app()
    app.dependency_overrides[get_session] = no_database
    with TestClient(app) as client:
        yield client


def test_the_web_app_gets_a_code(client: TestClient) -> None:
    response = client.get("/v1/auth/registration-status")
    assert (response.status_code, response.json()) == (503, ANSWER)
    assert response.headers["Retry-After"] == "30"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_a_sign_in_in_the_browser_returns_to_the_app(client: TestClient) -> None:
    response = client.get(
        "/v1/auth/iap", headers={"accept": "text/html,*/*"}, follow_redirects=False
    )
    assert response.status_code == 302
    assert response.headers["location"] == "/login?error=unavailable"


def test_an_agent_keeps_its_login(client: TestClient) -> None:
    response = client.post("/mcp", headers={"Authorization": "Bearer token"}, json={})
    assert (response.status_code, response.json()) == (503, ANSWER)
    form = {"grant_type": "refresh_token", "refresh_token": "x", "client_id": "tride-codex"}
    assert client.post("/token", data=form).status_code == 503


@pytest.mark.parametrize("agents_only", [False, True])
def test_a_start_without_a_database_checks_later(
    monkeypatch: pytest.MonkeyPatch, agents_only: bool
) -> None:
    calls: list[str] = []
    problem: list[Exception] = [DatabaseUnavailableError("stopped")]

    def check() -> None:
        calls.append("check")
        if problem:
            raise problem[0]

    monkeypatch.setattr(main, "check_embedding_setup", check)
    monkeypatch.setattr(
        main, "settings", get_settings().model_copy(update={"agents_only": agents_only})
    )
    path = "/.well-known/oauth-authorization-server"
    with TestClient(main.create_app(), raise_server_exceptions=False) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get(path).json() == ANSWER
        # A wrong embedding model still serves nothing.
        problem[0] = RuntimeError("wrong model")
        assert client.get(path).status_code == 500
        problem.clear()
        assert client.get(path).status_code == 200
        client.get(path)
    assert len(calls) == 4


def test_a_wrong_setup_still_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    def check() -> None:
        raise RuntimeError("wrong model")

    monkeypatch.setattr(main, "check_embedding_setup", check)
    with pytest.raises(RuntimeError, match="wrong model"):
        with TestClient(main.create_app()):
            pass
