"""Sign-in with the Google account that IAP already checked (decision D-089)."""

from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.auth.iap as iap
import api.auth.oidc as oidc
import api.routers.auth as password_routes
import api.routers.auth_oidc as routes
from api.dependencies import get_auth_service
from api.services.auth_service import NotInvitedError
from engine.config import get_settings

KEY = ec.generate_private_key(ec.SECP256R1())
AUDIENCE = "/projects/123456/global/backendServices/987"


@pytest.fixture(autouse=True)
def behind_iap(monkeypatch):
    monkeypatch.setattr(
        iap,
        "jwks_client",
        lambda uri: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=KEY.public_key())
        ),
    )
    _use_project(monkeypatch, "123456")


def _use_project(monkeypatch, number: str) -> None:
    settings = get_settings().model_copy(
        update={
            "iap_project_number": number,
            "oidc_google_client_id": "",
            "oidc_microsoft_client_id": "",
        }
    )
    for module in (iap, oidc, routes):
        monkeypatch.setattr(module, "get_settings", lambda: settings)


def _token(key=KEY, algorithm="ES256", **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://cloud.google.com/iap",
        "sub": "accounts.google.com:42",
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + 300,
        "email": "pat@example.com",
        **changes,
    }
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=algorithm)


class RecordingAuth:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error

    def sign_in_with_identity(self, **identity):
        self.calls.append(identity)
        if self.error:
            raise self.error
        return SimpleNamespace(), "session-token"


def _client(auth: RecordingAuth) -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)
    app.include_router(password_routes.router)
    app.dependency_overrides[get_auth_service] = lambda: auth
    return TestClient(app, follow_redirects=False)


def test_a_person_from_iap_is_signed_in_and_returns_to_the_page() -> None:
    auth = RecordingAuth()
    response = _client(auth).get(
        "/v1/auth/iap?next=/projects/42", headers={iap.IAP_HEADER: _token()}
    )
    assert response.status_code == 302
    assert response.headers["location"] == "/projects/42"
    assert "session-token" in response.headers["set-cookie"]
    assert auth.calls == [
        {
            "provider": "iap",
            "issuer": "https://cloud.google.com/iap",
            "subject": "accounts.google.com:42",
            "email": "pat@example.com",
            "name": None,
        }
    ]


@pytest.mark.parametrize(
    "token",
    [
        None,
        "not-a-token",
        _token(key=ec.generate_private_key(ec.SECP256R1())),
        _token(key="a-shared-secret-that-is-long-enough-for-hs256", algorithm="HS256"),
        _token(iss="https://accounts.google.com"),
        _token(exp=int(time.time()) - 3600),
        _token(aud="/projects/999/global/backendServices/987"),
        _token(aud="/projects/1234567/global/backendServices/987"),
        _token(aud="/projects/123456/apps/other"),
        _token(aud=None),
        _token(sub="securetoken.google.com/other:42"),
        _token(email=None),
    ],
)
def test_anything_else_is_refused(token: str | None) -> None:
    auth = RecordingAuth()
    headers = {
        # Not signed, so it must never count.
        "x-goog-authenticated-user-email": "accounts.google.com:pat@example.com",
        **({iap.IAP_HEADER: token} if token else {}),
    }
    response = _client(auth).get("/v1/auth/iap", headers=headers)
    assert response.headers["location"].startswith("/login?error=")
    assert "session-token" not in str(response.headers)
    assert auth.calls == []


def test_iap_access_alone_does_not_give_an_account() -> None:
    auth = RecordingAuth(NotInvitedError("pat@example.com"))
    response = _client(auth).get("/v1/auth/iap", headers={iap.IAP_HEADER: _token()})
    assert response.headers["location"] == "/login?error=not_invited"


def test_passwords_are_off_behind_iap() -> None:
    client = _client(RecordingAuth())
    assert [p["id"] for p in client.get("/v1/auth/providers").json()] == ["iap"]
    for path in ("login", "register"):
        body = {"email": "pat@example.com", "password": "long-enough"}
        assert client.post(f"/v1/auth/{path}", json=body).status_code == 403


def test_without_iap_the_token_is_ignored_and_passwords_work(monkeypatch) -> None:
    _use_project(monkeypatch, "")
    auth = RecordingAuth()
    client = _client(auth)
    assert client.get("/v1/auth/providers").json() == []
    response = client.get("/v1/auth/iap", headers={iap.IAP_HEADER: _token()})
    assert response.headers["location"] == "/login?error=unknown_provider"
    assert auth.calls == []
    assert oidc.password_sign_in_enabled()
