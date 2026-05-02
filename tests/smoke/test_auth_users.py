"""Smoke tests for browser-session (cookie) auth.

Exercises the `/v1/auth/*` routes. The shared `admin_session` fixture +
admin credentials live in conftest.py so manual dev (`make seed-admin`) and
the smoke suite share the same admin user.
"""

from __future__ import annotations

import secrets

import httpx

from tests.smoke.conftest import ADMIN_EMAIL, ADMIN_PASSWORD


def test_unauthenticated_me_returns_401(api_url: str) -> None:
    r = httpx.get(f"{api_url}/v1/auth/me", timeout=5.0)
    assert r.status_code == 401


def test_login_returns_user_and_sets_cookie(api_url: str, admin_session: httpx.Client) -> None:
    r = admin_session.post(
        "/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["is_admin"] is True
    assert "rag_session" in admin_session.cookies


def test_me_returns_admin_when_authenticated(admin_session: httpx.Client) -> None:
    r = admin_session.get("/v1/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == ADMIN_EMAIL
    assert body["is_admin"] is True


def test_invalid_password_rejected(api_url: str) -> None:
    r = httpx.post(
        f"{api_url}/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": "wrong-password"},
        timeout=5.0,
    )
    assert r.status_code == 401


def test_unknown_email_rejected(api_url: str) -> None:
    r = httpx.post(
        f"{api_url}/v1/auth/login",
        json={"email": f"nobody-{secrets.token_hex(4)}@example.com", "password": "whatever123"},
        timeout=5.0,
    )
    assert r.status_code == 401


def test_logout_clears_session(api_url: str) -> None:
    """Use a fresh client so we don't invalidate the session-scoped admin_session."""
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        r = client.post(
            "/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
        r.raise_for_status()
        assert client.get("/v1/auth/me").status_code == 200
        assert client.post("/v1/auth/logout").status_code == 204
        assert client.get("/v1/auth/me").status_code == 401


def test_unauthenticated_register_rejected_when_users_exist(api_url: str) -> None:
    r = httpx.post(
        f"{api_url}/v1/auth/register",
        json={
            "email": f"intruder-{secrets.token_hex(4)}@example.com",
            "password": "trying-to-register-12345",
        },
        timeout=5.0,
    )
    assert r.status_code == 403


def test_admin_can_invite_user(admin_session: httpx.Client) -> None:
    new_email = f"invitee-{secrets.token_hex(4)}@example.com"
    r = admin_session.post(
        "/v1/auth/register",
        json={"email": new_email, "password": "invited-user-pass-12345", "name": "Invitee"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == new_email
    assert body["is_admin"] is False  # invited users are not admins by default


def test_duplicate_email_rejected(admin_session: httpx.Client) -> None:
    r = admin_session.post(
        "/v1/auth/register",
        json={"email": ADMIN_EMAIL, "password": "another-password-12345"},
    )
    assert r.status_code == 409
