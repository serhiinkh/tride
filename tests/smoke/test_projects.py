"""Project CRUD smoke tests."""

from __future__ import annotations

import secrets

import httpx


def test_list_projects_returns_admins_projects(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.get("/v1/projects")
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert admin_project in ids


def test_get_project_returns_details(admin_session: httpx.Client, admin_project: str) -> None:
    r = admin_session.get(f"/v1/projects/{admin_project}")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == admin_project
    assert "name" in body and body["name"].startswith("smoke-")
    assert body["slug"].startswith("smoke-")


def test_create_project_accepts_explicit_slug(admin_session: httpx.Client) -> None:
    slug = f"slug-smoke-{secrets.token_hex(3)}"
    r = admin_session.post(
        "/v1/projects",
        json={"name": "Slug smoke", "slug": slug},
    )
    assert r.status_code == 201, r.text
    project_id = r.json()["id"]
    try:
        assert r.json()["slug"] == slug
        by_slug = admin_session.get(f"/v1/projects/{slug}")
        assert by_slug.status_code == 200, by_slug.text
        assert by_slug.json()["id"] == project_id
    finally:
        admin_session.delete(f"/v1/projects/{project_id}")


def test_duplicate_project_slug_is_409(admin_session: httpx.Client) -> None:
    slug = f"dup-slug-{secrets.token_hex(3)}"
    first = admin_session.post(
        "/v1/projects",
        json={"name": "First slug", "slug": slug},
    )
    assert first.status_code == 201, first.text
    project_id = first.json()["id"]
    try:
        second = admin_session.post(
            "/v1/projects",
            json={"name": "Second slug", "slug": slug},
        )
        assert second.status_code == 409
    finally:
        admin_session.delete(f"/v1/projects/{project_id}")


def test_invalid_project_slug_is_422(admin_session: httpx.Client) -> None:
    r = admin_session.post(
        "/v1/projects",
        json={"name": "Bad slug", "slug": "Bad Slug"},
    )
    assert r.status_code == 422


def test_project_slug_works_for_nested_routes(
    admin_session: httpx.Client, admin_project: str
) -> None:
    project = admin_session.get(f"/v1/projects/{admin_project}").json()
    r = admin_session.get(f"/v1/projects/{project['slug']}/files")
    assert r.status_code == 200, r.text


def test_patch_project_updates_name(admin_session: httpx.Client, admin_project: str) -> None:
    new_name = f"renamed-{secrets.token_hex(2)}"
    r = admin_session.patch(f"/v1/projects/{admin_project}", json={"name": new_name})
    assert r.status_code == 200
    assert r.json()["name"] == new_name


def test_unauthenticated_cannot_list_projects(api_url: str) -> None:
    r = httpx.get(f"{api_url}/v1/projects", timeout=5.0)
    assert r.status_code == 401


def test_get_unknown_project_returns_404(admin_session: httpx.Client) -> None:
    fake_id = "00000000-0000-0000-0000-000000000000"
    r = admin_session.get(f"/v1/projects/{fake_id}")
    assert r.status_code == 404
