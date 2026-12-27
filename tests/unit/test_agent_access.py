"""Agents reach a public service in the cloud, so it must serve nothing else."""

from __future__ import annotations

import asyncio

import pytest
from mcp.shared.auth import InvalidRedirectUriError
from pydantic import AnyUrl
from starlette.testclient import TestClient

from api import main, mcp_server
from api.auth.agent_clients import AGENT_CLIENT_NAMES, built_in_agent_client
from api.auth.oauth_provider import MCP_SCOPES, TrideOAuthProvider
from engine.config import get_settings

CLOUD_URL = "https://tride.example.com"
CLOUD = {
    "agents_only": True,
    "mcp_open_registration": False,
    "api_base_url": CLOUD_URL,
    "web_base_url": CLOUD_URL,
}


def _app(monkeypatch: pytest.MonkeyPatch, **settings: object):
    patched = get_settings().model_copy(update=settings)
    monkeypatch.setattr(main, "settings", patched)
    monkeypatch.setattr(mcp_server, "get_settings", lambda: patched)
    monkeypatch.setattr(main, "check_embedding_setup", lambda: None)
    return main.create_app()


def test_agent_service_has_only_agent_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(_app(monkeypatch, **CLOUD), base_url=CLOUD_URL) as client:
        assert client.get("/.well-known/oauth-authorization-server").status_code == 200
        assert client.get("/.well-known/oauth-protected-resource/mcp").status_code == 200
        assert client.post("/token").status_code == 401
        assert client.post("/revoke").status_code == 401
        # 401 and not 421: the library must accept the cloud host name.
        assert client.post("/mcp", json={}).status_code == 401
        for path in ("/authorize", "/register", "/v1/auth/me", "/v1/projects", "/_internal/jobs"):
            assert client.get(path).status_code == 404, path
            assert client.post(path, json={}).status_code == 404, path


def test_registration_is_not_advertised_when_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(_app(monkeypatch, **CLOUD), base_url=CLOUD_URL) as client:
        body = client.get("/.well-known/oauth-authorization-server").json()
    assert "registration_endpoint" not in body
    assert body["authorization_endpoint"] == f"{CLOUD_URL}/authorize"
    assert "none" in body["token_endpoint_auth_methods_supported"]


def test_main_service_keeps_authorize(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(_app(monkeypatch, **{**CLOUD, "agents_only": False})) as client:
        assert client.get("/authorize").status_code == 400
        assert client.post("/register", json={}).status_code == 404


@pytest.mark.parametrize("client_id", AGENT_CLIENT_NAMES)
def test_built_in_clients_need_no_registration_or_secret(client_id: str) -> None:
    client = asyncio.run(TrideOAuthProvider().get_client(client_id))
    assert client is not None
    assert client.client_name == AGENT_CLIENT_NAMES[client_id]
    assert client.token_endpoint_auth_method == "none"
    assert client.validate_scope(" ".join(MCP_SCOPES)) == MCP_SCOPES


@pytest.mark.parametrize(
    "uri",
    [
        "http://127.0.0.1:5123/callback",
        "http://localhost:61234/callback/abc",
        "http://[::1]:4000/callback",
    ],
)
def test_approval_goes_to_any_port_on_this_computer(uri: str) -> None:
    client = built_in_agent_client("tride-codex", MCP_SCOPES)
    assert client is not None
    assert client.validate_redirect_uri(AnyUrl(uri)) == AnyUrl(uri)


@pytest.mark.parametrize(
    "uri",
    [
        None,
        "https://evil.example.com/callback",
        "http://localhost.evil.example.com/callback",
        "http://127.0.0.1.evil.example.com/callback",
        "http://localhost@evil.example.com/callback",
        "http://user@localhost:5000/callback",
        "http://0.0.0.0:5000/callback",
        "http://192.168.1.5:5000/callback",
        "https://localhost:5000/callback",
        "myapp://localhost/callback",
        "javascript:alert(1)",
    ],
)
def test_approval_never_goes_elsewhere(uri: str | None) -> None:
    client = built_in_agent_client("tride-codex", MCP_SCOPES)
    assert client is not None
    with pytest.raises(InvalidRedirectUriError):
        client.validate_redirect_uri(AnyUrl(uri) if uri else None)
