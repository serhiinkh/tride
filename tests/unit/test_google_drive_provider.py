from __future__ import annotations

import httpx

from engine.connectors.google_drive import GoogleDriveProvider


def test_google_native_document_exports_to_docx() -> None:
    provider = GoogleDriveProvider()

    item = provider._to_connector_file(  # noqa: SLF001
        {
            "id": "doc-1",
            "name": "Roadmap",
            "mimeType": "application/vnd.google-apps.document",
            "version": "42",
            "modifiedTime": "2026-05-24T10:00:00Z",
        },
        parent_external_id="folder-1",
        display_path="/Docs",
    )

    assert item is not None
    assert item.name == "Roadmap.docx"
    assert (
        item.content_mime_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def test_unsupported_google_native_file_is_skipped() -> None:
    provider = GoogleDriveProvider()

    item = provider._to_connector_file(  # noqa: SLF001
        {
            "id": "form-1",
            "name": "Survey",
            "mimeType": "application/vnd.google-apps.form",
        },
        parent_external_id="folder-1",
        display_path="/Docs",
    )

    assert item is None


def test_list_items_walks_nested_folders() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/drive/v3/files/root":
            return httpx.Response(
                200,
                json={
                    "id": "root",
                    "name": "Drive root",
                    "mimeType": "application/vnd.google-apps.folder",
                    "trashed": False,
                },
            )
        if request.url.path == "/drive/v3/files":
            query = request.url.params.get("q")
            if query == "'root' in parents and trashed = false":
                return httpx.Response(
                    200,
                    json={
                        "files": [
                            {
                                "id": "folder-a",
                                "name": "Folder A",
                                "mimeType": "application/vnd.google-apps.folder",
                                "trashed": False,
                            }
                        ]
                    },
                )
            if query == "'folder-a' in parents and trashed = false":
                return httpx.Response(
                    200,
                    json={
                        "files": [
                            {
                                "id": "folder-b",
                                "name": "Folder B",
                                "mimeType": "application/vnd.google-apps.folder",
                                "trashed": False,
                            },
                            {
                                "id": "doc-1",
                                "name": "Plan.md",
                                "mimeType": "text/markdown",
                                "version": "1",
                                "trashed": False,
                            },
                        ]
                    },
                )
            if query == "'folder-b' in parents and trashed = false":
                return httpx.Response(200, json={"files": []})
        return httpx.Response(404, json={"error": "unexpected request"})

    provider = GoogleDriveProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))

    _, folders, files = provider.list_items(
        credentials={"access_token": "token"},
        root_external_id="root",
    )

    assert [folder.name for folder in folders] == ["Folder A", "Folder B"]
    assert [folder.parent_external_id for folder in folders] == ["root", "folder-a"]
    assert [folder.display_path for folder in folders] == [
        "/Drive root/Folder A",
        "/Drive root/Folder A/Folder B",
    ]
    assert len(files) == 1
    assert files[0].parent_external_id == "folder-a"
    assert files[0].display_path == "/Drive root/Folder A"
    assert all(
        request.url.params.get("corpora") == "allDrives"
        for request in requests
        if request.url.path == "/drive/v3/files"
    )
