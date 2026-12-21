"""Smoke-test fixtures.

These tests run against a *live* stack — start `make dev` and `make worker` in
two terminals before invoking `make smoke`. The API URL defaults to
http://127.0.0.1:18000 (Tride's 5-digit `1xxxx` port scheme — see
docs/PORTS.md) and can be overridden via SMOKE_API_URL.

Auth is cookie-based. The session-scoped `admin_session` fixture logs in (or
bootstraps if needed) using the local dev admin credentials. Manual UI
work can use the same admin via `make seed-admin`, so smoke and manual dev
coexist on the same DB without one blocking the other.

Override the credentials with TRIDE_ADMIN_EMAIL / TRIDE_ADMIN_PASSWORD env
vars if you want a non-default admin.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable, Iterator

import httpx
import pytest

ADMIN_EMAIL = os.environ.get("TRIDE_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.environ.get("TRIDE_ADMIN_PASSWORD", "local-dev-admin-password")


@pytest.fixture(scope="session")
def api_url() -> str:
    # Resolution order: explicit SMOKE_API_URL → shared API_URL from
    # .env → hardcoded fallback for fresh-clone safety. Lets you point
    # smoke at a non-default port by editing .env once.
    url = os.environ.get(
        "SMOKE_API_URL",
        os.environ.get("API_URL", "http://127.0.0.1:18000"),
    )
    try:
        httpx.get(f"{url}/healthz", timeout=2.0).raise_for_status()
    except (httpx.HTTPError, httpx.ConnectError) as e:
        pytest.exit(
            f"smoke tests require API to be reachable at {url}.\n"
            f"start it with `make dev` (and `make worker` for ingestion tests).\n"
            f"  underlying error: {e}",
            returncode=2,
        )
    providers = httpx.get(f"{url}/v1/auth/providers", timeout=5.0)
    if providers.status_code == 200 and providers.json():
        pytest.exit(
            "smoke tests sign in with the admin password, which is off while an "
            "identity provider is configured.\n"
            "run the API without the OIDC_* values to run smoke tests.",
            returncode=2,
        )
    return url


@pytest.fixture(scope="session", autouse=True)
def admin_session(api_url: str) -> Iterator[httpx.Client]:
    """httpx.Client whose cookie jar holds a valid admin session.

    autouse=True so the bootstrap (register-then-login) runs before any test —
    including ones that don't take admin_session as a parameter but assume at
    least one user exists in the DB."""
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        r = client.post(
            "/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
        if r.status_code != 200:
            # Bootstrap path: only works while the users table is empty. The
            # bootstrap-register endpoint also auto-logs the admin in via the
            # session cookie, so no follow-up login is needed.
            r = client.post(
                "/v1/auth/register",
                json={
                    "email": ADMIN_EMAIL,
                    "password": ADMIN_PASSWORD,
                    "name": "Tride Admin",
                },
            )
            if r.status_code != 201:
                pytest.exit(
                    f"could not bootstrap admin user (register {r.status_code}): {r.text}",
                    returncode=2,
                )
        yield client


@pytest.fixture()
def admin_project(admin_session: httpx.Client) -> Iterator[str]:
    """A fresh project per test, owned by admin. Yields the project id (str).
    Cleanup deletes the project (cascades to files/stores/etc)."""
    name = f"smoke-{secrets.token_hex(4)}"
    r = admin_session.post("/v1/projects", json={"name": name})
    r.raise_for_status()
    project_id = r.json()["id"]
    yield project_id
    admin_session.delete(f"/v1/projects/{project_id}")


@pytest.fixture()
def make_user(admin_session: httpx.Client, api_url: str) -> Callable[..., dict]:
    """Factory for fully-activated non-admin users.

    Direct registration is closed after bootstrap, so creating a user requires
    going through the invitation flow:
      1. admin spins up a throwaway project,
      2. admin POSTs /members with the invitee's email — backend creates the
         pending account + activation token,
      3. invitee POSTs /v1/auth/activate with the token + chosen password,
      4. throwaway project is deleted (membership cascades, user remains).

    The returned user has zero project memberships, which is what most tests
    that need an "outsider" actually want."""

    def _make(
        *, email: str | None = None, password: str = "user-password-12345", name: str = "Smoke User"
    ) -> dict:
        email = email or f"user-{secrets.token_hex(4)}@example.com"
        proj = admin_session.post(
            "/v1/projects", json={"name": f"tmp-invite-{secrets.token_hex(3)}"}
        )
        proj.raise_for_status()
        project_id = proj.json()["id"]
        try:
            inv = admin_session.post(f"/v1/projects/{project_id}/members", json={"email": email})
            inv.raise_for_status()
            activation_url = inv.json()["activation_url"]
            assert activation_url, "expected activation_url for newly-invited user"
            token = activation_url.split("token=", 1)[1]
            r = httpx.post(
                f"{api_url}/v1/auth/activate",
                json={"token": token, "password": password, "name": name},
                timeout=10.0,
            )
            r.raise_for_status()
            user_id = r.json()["id"]
        finally:
            admin_session.delete(f"/v1/projects/{project_id}")
        return {"email": email, "password": password, "id": user_id}

    return _make
