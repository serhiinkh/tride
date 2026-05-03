"""Chat CRUD smoke tests.

Send-message tests live in test_chat_messages.py (Phase B) so the LLM-backed
tests can be skipped independently when running offline."""

from __future__ import annotations

from collections.abc import Callable

import httpx


def test_list_chats_empty_for_new_project(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.get(f"/v1/projects/{admin_project}/chats")
    assert r.status_code == 200
    assert r.json() == []


def test_create_chat_default_title(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.post(f"/v1/projects/{admin_project}/chats", json={})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "New chat"
    assert body["project_id"] == admin_project


def test_create_chat_with_title(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={"title": "Onboarding questions"}
    )
    assert r.status_code == 201
    assert r.json()["title"] == "Onboarding questions"


def test_get_chat_includes_empty_messages_list(
    admin_session: httpx.Client, admin_project: str
) -> None:
    chat_id = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={}
    ).json()["id"]
    r = admin_session.get(f"/v1/projects/{admin_project}/chats/{chat_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["chat"]["id"] == chat_id
    assert body["messages"] == []


def test_rename_chat(
    admin_session: httpx.Client, admin_project: str
) -> None:
    chat_id = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={}
    ).json()["id"]
    r = admin_session.patch(
        f"/v1/projects/{admin_project}/chats/{chat_id}",
        json={"title": "Renamed chat"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Renamed chat"


def test_delete_chat(
    admin_session: httpx.Client, admin_project: str
) -> None:
    chat_id = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={}
    ).json()["id"]
    r = admin_session.delete(f"/v1/projects/{admin_project}/chats/{chat_id}")
    assert r.status_code == 204
    # Subsequent get is 404.
    r = admin_session.get(f"/v1/projects/{admin_project}/chats/{chat_id}")
    assert r.status_code == 404


def test_unknown_chat_returns_404(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.get(
        f"/v1/projects/{admin_project}/chats/00000000-0000-0000-0000-000000000000"
    )
    assert r.status_code == 404


def test_other_users_chats_invisible(
    api_url: str,
    admin_session: httpx.Client,
    admin_project: str,
    make_user: Callable[..., dict],
) -> None:
    """A second project member can't see the admin's chats and gets 404 on
    direct access — chats are private to their creator."""
    # Admin creates a chat in their project.
    chat_id = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={"title": "Admin's secret"}
    ).json()["id"]

    # Create a second user, add them to the project.
    other = make_user()
    admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": other["email"]}
    ).raise_for_status()

    with httpx.Client(base_url=api_url, timeout=10.0) as other_client:
        other_client.post(
            "/v1/auth/login",
            json={"email": other["email"], "password": other["password"]},
        ).raise_for_status()

        # Their chat list for the same project is empty.
        r = other_client.get(f"/v1/projects/{admin_project}/chats")
        assert r.status_code == 200
        assert r.json() == []

        # Direct access to admin's chat is 404 (don't leak existence).
        r = other_client.get(f"/v1/projects/{admin_project}/chats/{chat_id}")
        assert r.status_code == 404

        # Attempting to delete also 404s.
        r = other_client.delete(f"/v1/projects/{admin_project}/chats/{chat_id}")
        assert r.status_code == 404


def test_outsider_cannot_list_chats(
    api_url: str,
    admin_project: str,
    make_user: Callable[..., dict],
) -> None:
    """A user who isn't a project member can't see the chat list at all (404
    from the membership dependency, not 200/empty)."""
    outsider = make_user()
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        client.post(
            "/v1/auth/login",
            json={"email": outsider["email"], "password": outsider["password"]},
        ).raise_for_status()
        r = client.get(f"/v1/projects/{admin_project}/chats")
        assert r.status_code == 404


def test_chat_title_too_long_rejected(
    admin_session: httpx.Client, admin_project: str
) -> None:
    too_long = "x" * 256
    r = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={"title": too_long}
    )
    # Pydantic's max_length=255 catches it before the service does → 422.
    assert r.status_code == 422


def test_list_orders_recent_first(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """Chats are returned newest-updated first (sidebar ordering)."""
    a = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={"title": "First"}
    ).json()["id"]
    b = admin_session.post(
        f"/v1/projects/{admin_project}/chats", json={"title": "Second"}
    ).json()["id"]
    # Touch `a` by renaming to push it back to the top.
    admin_session.patch(
        f"/v1/projects/{admin_project}/chats/{a}", json={"title": "First (renamed)"}
    ).raise_for_status()
    listing = admin_session.get(f"/v1/projects/{admin_project}/chats").json()
    assert [c["id"] for c in listing[:2]] == [a, b]


