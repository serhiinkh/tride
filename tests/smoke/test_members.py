"""Project membership smoke tests."""

from __future__ import annotations

import secrets

import httpx
import pytest


@pytest.fixture()
def second_user(admin_session: httpx.Client) -> dict:
    """A second user invited by admin (returns {email, password})."""
    email = f"member-{secrets.token_hex(4)}@example.com"
    password = "member-password-12345"
    r = admin_session.post(
        "/v1/auth/register",
        json={"email": email, "password": password, "name": "Member"},
    )
    r.raise_for_status()
    return {"email": email, "password": password, "id": r.json()["id"]}


def test_invite_existing_user_succeeds(
    admin_session: httpx.Client, admin_project: str, second_user: dict
) -> None:
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": second_user["email"], "role": "member"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == second_user["email"]
    assert body["role"] == "member"


def test_invite_unknown_email_returns_404(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": f"ghost-{secrets.token_hex(4)}@example.com"},
    )
    assert r.status_code == 404


def test_list_members_includes_owner(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.get(f"/v1/projects/{admin_project}/members")
    assert r.status_code == 200
    members = r.json()
    assert len(members) >= 1
    assert any(m["role"] == "owner" for m in members)


def test_cannot_remove_last_owner(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """Find the (only) owner and try to remove them."""
    members = admin_session.get(f"/v1/projects/{admin_project}/members").json()
    owners = [m for m in members if m["role"] == "owner"]
    assert len(owners) == 1
    r = admin_session.delete(
        f"/v1/projects/{admin_project}/members/{owners[0]['user_id']}"
    )
    assert r.status_code == 409


def test_remove_member_succeeds(
    admin_session: httpx.Client, admin_project: str, second_user: dict
) -> None:
    # invite first
    admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": second_user["email"]},
    )
    r = admin_session.delete(
        f"/v1/projects/{admin_project}/members/{second_user['id']}"
    )
    assert r.status_code == 204
