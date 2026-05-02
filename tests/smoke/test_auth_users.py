"""Smoke tests for browser-session (cookie) auth.

Exercises `/v1/auth/*`. The shared `admin_session` fixture + admin
credentials live in conftest.py so manual dev (`make seed-admin`) and the
smoke suite share the same admin user.

After bootstrap, account creation goes through the invitation flow
(`make_user` factory in conftest), not direct `/v1/auth/register`.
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


def test_registration_status_after_bootstrap(api_url: str) -> None:
    """Once the admin exists, the bootstrap window is closed."""
    r = httpx.get(f"{api_url}/v1/auth/registration-status", timeout=5.0)
    assert r.status_code == 200
    assert r.json() == {"bootstrap": False}


def test_register_after_bootstrap_returns_403(api_url: str) -> None:
    r = httpx.post(
        f"{api_url}/v1/auth/register",
        json={
            "email": f"intruder-{secrets.token_hex(4)}@example.com",
            "password": "trying-to-register-12345",
        },
        timeout=5.0,
    )
    assert r.status_code == 403


def test_invitation_flow_end_to_end(
    api_url: str, admin_session: httpx.Client
) -> None:
    """Admin invites via project members → invitee resolves token → activates → can log in."""
    email = f"invitee-{secrets.token_hex(4)}@example.com"
    password = "invited-user-pass-12345"

    proj = admin_session.post(
        "/v1/projects", json={"name": f"invite-test-{secrets.token_hex(3)}"}
    )
    proj.raise_for_status()
    pid = proj.json()["id"]
    try:
        inv = admin_session.post(
            f"/v1/projects/{pid}/members", json={"email": email}
        )
        assert inv.status_code == 201, inv.text
        body = inv.json()
        assert body["is_pending"] is True
        activation_url = body["activation_url"]
        assert activation_url and "token=" in activation_url
        token = activation_url.split("token=", 1)[1]

        # Token resolves to email without consuming it.
        r = httpx.get(f"{api_url}/v1/auth/invitation/{token}", timeout=5.0)
        assert r.status_code == 200
        assert r.json() == {"email": email}

        # Login is rejected before activation.
        r = httpx.post(
            f"{api_url}/v1/auth/login",
            json={"email": email, "password": password},
            timeout=5.0,
        )
        assert r.status_code == 403

        # Activate.
        r = httpx.post(
            f"{api_url}/v1/auth/activate",
            json={"token": token, "password": password, "name": "Invitee"},
            timeout=5.0,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == email
        assert body["is_admin"] is False

        # Token is consumed — second resolve is 404.
        r = httpx.get(f"{api_url}/v1/auth/invitation/{token}", timeout=5.0)
        assert r.status_code == 404

        # User can now log in.
        with httpx.Client(base_url=api_url, timeout=10.0) as client:
            r = client.post(
                "/v1/auth/login", json={"email": email, "password": password}
            )
            assert r.status_code == 200
    finally:
        admin_session.delete(f"/v1/projects/{pid}")


def test_invitation_unknown_token_returns_404(api_url: str) -> None:
    r = httpx.get(
        f"{api_url}/v1/auth/invitation/totally-fake-token-{secrets.token_hex(8)}",
        timeout=5.0,
    )
    assert r.status_code == 404


def test_activate_unknown_token_returns_404(api_url: str) -> None:
    r = httpx.post(
        f"{api_url}/v1/auth/activate",
        json={
            "token": f"fake-{secrets.token_hex(8)}",
            "password": "good-password-12345",
            "name": "Nobody",
        },
        timeout=5.0,
    )
    assert r.status_code == 404
