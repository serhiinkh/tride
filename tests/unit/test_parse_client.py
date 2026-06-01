from __future__ import annotations

from engine.logging import TraceContext, bind_trace_context, clear_trace_context
from engine.ingestion import parse_client


def test_parse_client_skips_auth_for_localhost_http_url(monkeypatch) -> None:
    def fail_oidc_token(audience: str) -> str:
        raise AssertionError("OIDC token should not be fetched for local HTTP parse URLs")

    monkeypatch.setattr(parse_client, "_oidc_token", fail_oidc_token)

    assert parse_client._auth_headers("http://localhost:18081") == {}


def test_parse_client_skips_auth_for_compose_http_url(monkeypatch) -> None:
    def fail_oidc_token(audience: str) -> str:
        raise AssertionError("OIDC token should not be fetched for compose HTTP parse URLs")

    monkeypatch.setattr(parse_client, "_oidc_token", fail_oidc_token)

    assert parse_client._auth_headers("http://parse:8080") == {}


def test_parse_client_uses_oidc_for_https_url(monkeypatch) -> None:
    audiences: list[str] = []

    def fake_oidc_token(audience: str) -> str:
        audiences.append(audience)
        return "token"

    monkeypatch.setattr(parse_client, "_oidc_token", fake_oidc_token)

    assert parse_client._auth_headers("https://parse-service.run.app") == {
        "Authorization": "Bearer token"
    }
    assert audiences == ["https://parse-service.run.app"]


def test_parse_client_forwards_trace_context_for_parse_request(monkeypatch) -> None:
    def fail_oidc_token(audience: str) -> str:
        raise AssertionError("OIDC token should not be fetched for local HTTP parse URLs")

    monkeypatch.setattr(parse_client, "_oidc_token", fail_oidc_token)
    bind_trace_context(
        TraceContext(
            trace_id="105445aa7843bc8bf206b12000100000",
            span_id="42",
            sampled=True,
            request_id="request-1",
        )
    )
    try:
        assert parse_client._headers("http://localhost:18081") == {
            "X-Cloud-Trace-Context": "105445aa7843bc8bf206b12000100000/42;o=1"
        }
    finally:
        clear_trace_context()
