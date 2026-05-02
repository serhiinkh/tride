"""Cross-user isolation: a non-member can't see a project's contents."""

from __future__ import annotations

import secrets

import httpx
import pytest


@pytest.fixture()
def outsider_session(admin_session: httpx.Client, api_url: str):
    """A second user that is NOT a member of admin_project."""
    email = f"outsider-{secrets.token_hex(4)}@example.com"
    password = "outsider-password-12345"
    r = admin_session.post(
        "/v1/auth/register",
        json={"email": email, "password": password, "name": "Outsider"},
    )
    r.raise_for_status()
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        client.post(
            "/v1/auth/login", json={"email": email, "password": password}
        ).raise_for_status()
        yield client


def test_non_member_gets_404_on_project_get(
    outsider_session: httpx.Client, admin_project: str
) -> None:
    r = outsider_session.get(f"/v1/projects/{admin_project}")
    assert r.status_code == 404


def test_non_member_cannot_list_files(
    outsider_session: httpx.Client, admin_project: str
) -> None:
    r = outsider_session.get(f"/v1/projects/{admin_project}/files")
    assert r.status_code == 404


def test_non_member_cannot_search(
    outsider_session: httpx.Client, admin_project: str
) -> None:
    r = outsider_session.post(
        f"/v1/projects/{admin_project}/search", json={"query": "anything"}
    )
    assert r.status_code == 404


def test_non_member_does_not_see_project_in_list(
    outsider_session: httpx.Client, admin_project: str
) -> None:
    """Outsider's own project list should not include admin's project."""
    r = outsider_session.get("/v1/projects")
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert admin_project not in ids
