"""Project membership smoke tests."""

from __future__ import annotations

import secrets
from collections.abc import Callable

import httpx


def test_invite_existing_user_succeeds(
    admin_session: httpx.Client,
    admin_project: str,
    make_user: Callable[..., dict],
) -> None:
    """Inviting an already-activated user just adds the membership — no
    activation_url is returned because there's no new token."""
    user = make_user()
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": user["email"]},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == user["email"]
    assert body["role"] == "member"
    assert body["is_pending"] is False
    assert body["activation_url"] is None


def test_invite_unknown_email_creates_pending_user(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """Inviting an email with no account auto-creates a pending user and
    surfaces an activation URL the admin can copy/share."""
    email = f"ghost-{secrets.token_hex(4)}@example.com"
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": email},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == email
    assert body["is_pending"] is True
    assert body["activation_url"] and "token=" in body["activation_url"]


def test_pending_member_shows_in_list(
    admin_session: httpx.Client, admin_project: str
) -> None:
    email = f"pending-{secrets.token_hex(4)}@example.com"
    admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": email}
    ).raise_for_status()
    members = admin_session.get(f"/v1/projects/{admin_project}/members").json()
    pending = [m for m in members if m["email"] == email]
    assert len(pending) == 1
    assert pending[0]["is_pending"] is True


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
    admin_session: httpx.Client,
    admin_project: str,
    make_user: Callable[..., dict],
) -> None:
    user = make_user()
    admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": user["email"]},
    ).raise_for_status()
    r = admin_session.delete(
        f"/v1/projects/{admin_project}/members/{user['id']}"
    )
    assert r.status_code == 204


def test_invite_same_email_twice_is_409(
    admin_session: httpx.Client, admin_project: str
) -> None:
    email = f"dup-{secrets.token_hex(4)}@example.com"
    admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": email}
    ).raise_for_status()
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": email}
    )
    assert r.status_code == 409


def test_resend_invite_returns_fresh_link(
    api_url: str, admin_session: httpx.Client, admin_project: str
) -> None:
    """Resending an invite invalidates the old token and issues a new one."""
    email = f"resend-{secrets.token_hex(4)}@example.com"
    invite = admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": email}
    )
    invite.raise_for_status()
    body = invite.json()
    user_id = body["user_id"]
    old_token = body["activation_url"].split("token=", 1)[1]

    resend = admin_session.post(
        f"/v1/projects/{admin_project}/members/{user_id}/resend-invite"
    )
    assert resend.status_code == 200, resend.text
    new_token = resend.json()["activation_url"].split("token=", 1)[1]
    assert new_token != old_token

    # Old token is dead, new token works.
    assert httpx.get(f"{api_url}/v1/auth/invitation/{old_token}", timeout=5.0).status_code == 404
    assert httpx.get(f"{api_url}/v1/auth/invitation/{new_token}", timeout=5.0).status_code == 200


def test_resend_invite_for_activated_user_is_409(
    api_url: str,
    admin_session: httpx.Client,
    admin_project: str,
    make_user,
) -> None:
    user = make_user()
    admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": user["email"]}
    ).raise_for_status()
    r = admin_session.post(
        f"/v1/projects/{admin_project}/members/{user['id']}/resend-invite"
    )
    assert r.status_code == 409
