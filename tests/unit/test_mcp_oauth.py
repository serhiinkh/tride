from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from starlette.testclient import TestClient

from api import mcp_server
from api.auth.oauth_provider import TrideAccessToken, TrideOAuthProvider

from api.auth.oauth_provider import _client_metadata_with_supported_scopes
from api.main import create_app
from api.mcp_server import create_mcp_app


def test_mcp_oauth_metadata_routes() -> None:
    with TestClient(create_mcp_app()) as client:
        auth = client.get("/.well-known/oauth-authorization-server")
        assert auth.status_code == 200
        auth_body = auth.json()
        assert auth_body["authorization_endpoint"] == "http://localhost:18000/authorize"
        assert auth_body["token_endpoint"] == "http://localhost:18000/token"
        assert auth_body["registration_endpoint"] == "http://localhost:18000/register"
        assert auth_body["scopes_supported"] == [
            "search:read",
            "files:read",
            "files:write",
        ]

        resource = client.get("/.well-known/oauth-protected-resource/mcp")
        assert resource.status_code == 200
        resource_body = resource.json()
        assert resource_body["resource"] == "http://localhost:18000/mcp"
        assert resource_body["authorization_servers"] == ["http://localhost:18000/"]
        assert resource_body["scopes_supported"] == [
            "search:read",
            "files:read",
            "files:write",
        ]


def test_oauth_client_metadata_is_upgraded_with_supported_scopes() -> None:
    metadata = _client_metadata_with_supported_scopes(
        {
            "client_name": "Codex",
            "scope": "search:read files:read",
        }
    )

    assert metadata["scope"] == "search:read files:read files:write"


def test_mcp_endpoint_requires_oauth_bearer_token() -> None:
    with TestClient(create_mcp_app()) as client:
        response = client.post("/mcp", json={})

    assert response.status_code == 401
    assert response.json()["error"] == "invalid_token"
    assert "oauth-protected-resource/mcp" in response.headers["www-authenticate"]


def test_main_app_mounts_mcp_without_shadowing_api_routes() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/.well-known/oauth-authorization-server").status_code == 200
        response = client.post("/mcp", json={})

    assert response.status_code == 401
    assert "oauth-protected-resource/mcp" in response.headers["www-authenticate"]


def test_mcp_authenticated_tool_result_keeps_wire_format(monkeypatch) -> None:
    project_id = uuid4()

    async def load_access_token(self, token: str):
        if token != "unit-test-token":
            return None
        return TrideAccessToken(
            token=token,
            client_id="unit-test-client",
            scopes=["search:read", "files:read"],
            user_id=uuid4(),
            project_id=project_id,
        )

    class SearchService:
        def __init__(self, session):
            pass

        def search_tickets(self, **kwargs):
            return []

        def search(self, **kwargs):
            assert kwargs["project_id"] == project_id
            assert kwargs["query"] == "upgrade check"
            return []

    monkeypatch.setattr(TrideOAuthProvider, "load_access_token", load_access_token)
    monkeypatch.setattr(
        mcp_server, "get_sessionmaker", lambda: lambda: nullcontext(SimpleNamespace(info={}))
    )
    monkeypatch.setattr(mcp_server, "SearchService", SearchService)
    headers = {
        "Authorization": "Bearer unit-test-token",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    with TestClient(create_mcp_app(), base_url="http://localhost:18000") as client:
        response = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "search", "arguments": {"query": "upgrade check"}},
            },
        )
    assert response.status_code == 200
    if response.headers["content-type"].startswith("text/event-stream"):
        data = next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        body = json.loads(data)
    else:
        body = response.json()
    result = body["result"]
    assert result.get("isError", False) is False
    assert "structuredContent" not in result
    assert result["content"][0]["type"] == "text"
    assert result["content"][0]["text"] == 'No hits found for "upgrade check".'
