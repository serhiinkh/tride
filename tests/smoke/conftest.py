"""Smoke-test fixtures.

These tests run against a *live* stack — start `make dev` and `make worker` in
two terminals before invoking `make smoke`. The API URL defaults to
http://127.0.0.1:8000 and can be overridden via SMOKE_API_URL.

Auth is cookie-based. The session-scoped `admin_session` fixture logs in (or
bootstraps if needed) using the **shared dev admin** credentials. Manual UI
work uses the same admin via `make seed-admin`, so smoke and manual dev
coexist on the same DB without one blocking the other.

Override the credentials with TRIDE_ADMIN_EMAIL / TRIDE_ADMIN_PASSWORD env
vars if you want a non-default admin.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import httpx
import pytest

ADMIN_EMAIL = os.environ.get("TRIDE_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.environ.get("TRIDE_ADMIN_PASSWORD", "tride-admin-password-12345")


@pytest.fixture(scope="session")
def api_url() -> str:
    url = os.environ.get("SMOKE_API_URL", "http://127.0.0.1:8000")
    try:
        httpx.get(f"{url}/healthz", timeout=2.0).raise_for_status()
    except (httpx.HTTPError, httpx.ConnectError) as e:
        pytest.exit(
            f"smoke tests require API to be reachable at {url}.\n"
            f"start it with `make dev` (and `make worker` for ingestion tests).\n"
            f"  underlying error: {e}",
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
            r = client.post(
                "/v1/auth/login",
                json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
            )
            r.raise_for_status()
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
