"""Project-scoped API token smoke tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx


def _create_token(
    client: httpx.Client,
    project_id: str,
    *,
    name: str = "smoke-token",
    scopes: list[str] | None = None,
    expires_at: str | None = None,
) -> dict:
    r = client.post(
        f"/v1/projects/{project_id}/tokens",
        json={
            "name": name,
            "scopes": scopes or ["search:read", "files:read"],
            "expires_at": expires_at,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_owner_can_create_list_and_revoke_project_token(
    admin_session: httpx.Client, admin_project: str
) -> None:
    created = _create_token(admin_session, admin_project)
    raw = created["token"]
    assert raw.startswith("tride_pt_")
    assert created["token_prefix"] == raw[:18]

    listed = admin_session.get(f"/v1/projects/{admin_project}/tokens")
    assert listed.status_code == 200, listed.text
    row = next(t for t in listed.json() if t["id"] == created["id"])
    assert "token" not in row
    assert row["token_prefix"] == created["token_prefix"]

    revoked = admin_session.delete(f"/v1/projects/{admin_project}/tokens/{created['id']}")
    assert revoked.status_code == 204, revoked.text


def test_member_cannot_manage_project_tokens(
    admin_session: httpx.Client,
    admin_project: str,
    make_user: Callable[..., dict],
    api_url: str,
) -> None:
    user = make_user()
    admin_session.post(
        f"/v1/projects/{admin_project}/members",
        json={"email": user["email"]},
    ).raise_for_status()

    with httpx.Client(base_url=api_url, timeout=10.0) as member:
        member.post(
            "/v1/auth/login",
            json={"email": user["email"], "password": user["password"]},
        ).raise_for_status()
        assert member.get(f"/v1/projects/{admin_project}/tokens").status_code == 403
        assert (
            member.post(
                f"/v1/projects/{admin_project}/tokens",
                json={"name": "member-token", "scopes": ["files:read"]},
            ).status_code
            == 403
        )


def test_files_read_token_can_list_files_and_chunks(
    admin_session: httpx.Client, admin_project: str, tmp_path: Path
) -> None:
    fp = tmp_path / "token-smoke.txt"
    fp.write_text("token smoke file", encoding="utf-8")
    with fp.open("rb") as f:
        upload = admin_session.post(
            f"/v1/projects/{admin_project}/files",
            files={"file": ("token-smoke.txt", f, "text/plain")},
        )
    assert upload.status_code == 201, upload.text
    file_id = upload.json()["id"]

    token = _create_token(admin_session, admin_project, scopes=["files:read"])["token"]
    headers = _bearer(token)

    files = httpx.get(
        f"{admin_session.base_url}/v1/projects/{admin_project}/files",
        headers=headers,
        timeout=10.0,
    )
    assert files.status_code == 200, files.text
    assert any(f["id"] == file_id for f in files.json())

    chunks = httpx.get(
        f"{admin_session.base_url}/v1/projects/{admin_project}/files/{file_id}/chunks",
        headers=headers,
        timeout=10.0,
    )
    assert chunks.status_code == 200, chunks.text

    listed = admin_session.get(f"/v1/projects/{admin_project}/tokens").json()
    row = next(t for t in listed if t["token_prefix"] == token[:18])
    assert row["last_used_at"] is not None


def test_search_read_token_can_query_without_cookie(
    admin_session: httpx.Client, admin_project: str
) -> None:
    project_slug = admin_session.get(f"/v1/projects/{admin_project}").json()["slug"]
    token = _create_token(admin_session, admin_project, scopes=["search:read"])["token"]
    r = httpx.post(
        f"{admin_session.base_url}/v1/projects/{project_slug}/query",
        headers=_bearer(token),
        json={"query": "anything", "hits": []},
        timeout=10.0,
    )
    assert r.status_code == 200, r.text
    assert "answer" in r.json()


def test_project_token_management_accepts_project_slug(
    admin_session: httpx.Client, admin_project: str
) -> None:
    project_slug = admin_session.get(f"/v1/projects/{admin_project}").json()["slug"]
    created = _create_token(admin_session, project_slug, scopes=["files:read"])

    listed = admin_session.get(f"/v1/projects/{project_slug}/tokens")
    assert listed.status_code == 200, listed.text
    assert any(t["id"] == created["id"] for t in listed.json())

    revoked = admin_session.delete(f"/v1/projects/{project_slug}/tokens/{created['id']}")
    assert revoked.status_code == 204, revoked.text


def test_revoked_and_expired_tokens_are_rejected(
    admin_session: httpx.Client, admin_project: str
) -> None:
    revoked = _create_token(admin_session, admin_project, scopes=["files:read"])
    admin_session.delete(f"/v1/projects/{admin_project}/tokens/{revoked['id']}").raise_for_status()
    r = httpx.get(
        f"{admin_session.base_url}/v1/projects/{admin_project}/files",
        headers=_bearer(revoked["token"]),
        timeout=10.0,
    )
    assert r.status_code == 401

    expired = _create_token(
        admin_session,
        admin_project,
        scopes=["files:read"],
        expires_at="2000-01-01T00:00:00Z",
    )
    r = httpx.get(
        f"{admin_session.base_url}/v1/projects/{admin_project}/files",
        headers=_bearer(expired["token"]),
        timeout=10.0,
    )
    assert r.status_code == 401


def test_project_token_cannot_cross_projects_or_mutate(
    admin_session: httpx.Client, admin_project: str
) -> None:
    other = admin_session.post("/v1/projects", json={"name": "token-other"})
    other.raise_for_status()
    other_project = other.json()["id"]
    try:
        token = _create_token(admin_session, admin_project)["token"]
        headers = _bearer(token)

        cross_project = httpx.get(
            f"{admin_session.base_url}/v1/projects/{other_project}/files",
            headers=headers,
            timeout=10.0,
        )
        assert cross_project.status_code == 401

        mutate_project = httpx.patch(
            f"{admin_session.base_url}/v1/projects/{admin_project}",
            headers=headers,
            json={"name": "token-mutate"},
            timeout=10.0,
        )
        assert mutate_project.status_code == 401

        upload = httpx.post(
            f"{admin_session.base_url}/v1/projects/{admin_project}/files",
            headers=headers,
            files={"file": ("forbidden.txt", b"nope", "text/plain")},
            timeout=10.0,
        )
        assert upload.status_code == 401
    finally:
        admin_session.delete(f"/v1/projects/{other_project}")
