"""Folders smoke tests: CRUD + path denormalization on rename."""

from __future__ import annotations

import secrets
from io import BytesIO

import httpx


def test_create_root_folder(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.post(
        f"/v1/projects/{admin_project}/folders",
        json={"name": "Acme"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Acme"
    assert body["parent_folder_id"] is None
    assert body["path"] == "/Acme/"


def test_nested_folder_inherits_parent_path(
    admin_session: httpx.Client, admin_project: str
) -> None:
    parent = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "Acme"}
    ).json()
    child = admin_session.post(
        f"/v1/projects/{admin_project}/folders",
        json={"name": "q1", "parent_folder_id": parent["id"]},
    )
    assert child.status_code == 201, child.text
    body = child.json()
    assert body["path"] == "/Acme/q1/"
    assert body["parent_folder_id"] == parent["id"]


def test_duplicate_root_folder_returns_409(
    admin_session: httpx.Client, admin_project: str
) -> None:
    admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "Beta"}
    ).raise_for_status()
    r = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "Beta"}
    )
    assert r.status_code == 409


def test_invalid_name_with_slash_rejected(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "bad/name"}
    )
    assert r.status_code == 422


def test_list_folders_returns_all(
    admin_session: httpx.Client, admin_project: str
) -> None:
    a = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "A"}
    ).json()
    admin_session.post(
        f"/v1/projects/{admin_project}/folders",
        json={"name": "nested", "parent_folder_id": a["id"]},
    ).raise_for_status()
    r = admin_session.get(f"/v1/projects/{admin_project}/folders")
    assert r.status_code == 200
    body = r.json()
    paths = {f["path"] for f in body}
    assert "/A/" in paths
    assert "/A/nested/" in paths


def test_rename_updates_descendant_paths(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """Renaming a folder must rewrite ``path`` for descendant folders AND
    `folder_path` for files inside the subtree."""
    a = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "A"}
    ).json()
    nested = admin_session.post(
        f"/v1/projects/{admin_project}/folders",
        json={"name": "nested", "parent_folder_id": a["id"]},
    ).json()

    # Upload a file into the nested folder.
    fname = f"file-{secrets.token_hex(2)}.txt"
    up = admin_session.post(
        f"/v1/projects/{admin_project}/files",
        files={"file": (fname, BytesIO(b"hello world"), "text/plain")},
        data={"folder_id": nested["id"]},
    )
    up.raise_for_status()
    file_id = up.json()["id"]
    assert up.json()["folder_path"] == "/A/nested/"

    # Rename the parent → both descendant folder and the file should update.
    r = admin_session.patch(
        f"/v1/projects/{admin_project}/folders/{a['id']}",
        json={"name": "Alpha"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "/Alpha/"

    folders = {
        f["id"]: f
        for f in admin_session.get(
            f"/v1/projects/{admin_project}/folders"
        ).json()
    }
    assert folders[nested["id"]]["path"] == "/Alpha/nested/"

    file_after = admin_session.get(
        f"/v1/projects/{admin_project}/files/{file_id}"
    ).json()
    assert file_after["folder_path"] == "/Alpha/nested/"


def test_delete_cascades_to_files(
    admin_session: httpx.Client, admin_project: str
) -> None:
    folder = admin_session.post(
        f"/v1/projects/{admin_project}/folders", json={"name": "ToDelete"}
    ).json()
    fname = f"doomed-{secrets.token_hex(2)}.txt"
    file_id = admin_session.post(
        f"/v1/projects/{admin_project}/files",
        files={"file": (fname, BytesIO(b"goodbye"), "text/plain")},
        data={"folder_id": folder["id"]},
    ).json()["id"]

    r = admin_session.delete(
        f"/v1/projects/{admin_project}/folders/{folder['id']}"
    )
    assert r.status_code == 204

    # File is gone (cascade) — explicit get returns 404.
    assert (
        admin_session.get(f"/v1/projects/{admin_project}/files/{file_id}").status_code
        == 404
    )


def test_unknown_folder_returns_404(
    admin_session: httpx.Client, admin_project: str
) -> None:
    r = admin_session.get(
        f"/v1/projects/{admin_project}/folders"
    )
    r.raise_for_status()
    r = admin_session.delete(
        f"/v1/projects/{admin_project}/folders/00000000-0000-0000-0000-000000000000"
    )
    assert r.status_code == 404
