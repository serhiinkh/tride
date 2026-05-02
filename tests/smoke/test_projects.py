"""Project CRUD smoke tests."""

from __future__ import annotations

import secrets

import httpx


def test_list_projects_returns_admins_projects(admin_session: httpx.Client, admin_project: str) -> None:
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
