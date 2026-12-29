"""Folder listing for the in-app Google Drive browser (SI-006)."""

from __future__ import annotations

import httpx
import pytest

from engine.connectors.google_drive import (
    GoogleDriveAccessEndedError,
    GoogleDriveAPIError,
    GoogleDriveProvider,
    OAuthClientCredentials,
)

FOLDER = "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
CREDENTIALS = {"access_token": "token"}


def _provider(responses: dict[str, dict]) -> tuple[GoogleDriveProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=responses[request.url.path.rsplit("/", 1)[-1]])

    return GoogleDriveProvider(
        client=httpx.Client(transport=httpx.MockTransport(handler))
    ), requests


def _params(request: httpx.Request) -> dict[str, str]:
    return dict(request.url.params)


def test_my_drive_top_level() -> None:
    provider, requests = _provider(
        {
            "files": {
                "files": [
                    {"id": "f1", "name": "Docs", "mimeType": "application/vnd.google-apps.folder"},
                    {"id": "x1", "name": "notes.pdf", "mimeType": "application/pdf"},
                ],
                "nextPageToken": "p2",
            }
        }
    )

    folders, next_token = provider.list_folders(credentials=CREDENTIALS, location="my_drive")

    assert [(f.id, f.is_folder) for f in folders] == [("f1", True), ("x1", False)]
    assert next_token == "p2"
    params = _params(requests[0])
    assert params["q"] == "'root' in parents and trashed = false"
    assert params["corpora"] == "user"
    assert params["orderBy"] == "folder,name_natural"
    assert requests[0].headers["authorization"] == "Bearer token"


def test_inside_a_folder_searches_all_drives() -> None:
    provider, requests = _provider({"files": {"files": []}})

    provider.list_folders(credentials=CREDENTIALS, location="shared_drives", parent_id="abc_-1")

    params = _params(requests[0])
    assert params["q"] == "'abc_-1' in parents and trashed = false"
    assert params["corpora"] == "allDrives"
    assert params["supportsAllDrives"] == "true"


def test_shared_with_me() -> None:
    provider, requests = _provider({"files": {"files": []}})

    provider.list_folders(credentials=CREDENTIALS, location="shared_with_me")

    assert _params(requests[0])["q"] == f"sharedWithMe = true and {FOLDER}"


def test_shared_drives_list_drives_as_folders() -> None:
    provider, requests = _provider({"drives": {"drives": [{"id": "d1", "name": "Team"}]}})

    folders, next_token = provider.list_folders(credentials=CREDENTIALS, location="shared_drives")

    assert requests[0].url.path.endswith("/drives")
    assert [(f.id, f.name, f.shared_drive) for f in folders] == [("d1", "Team", True)]
    assert next_token is None


def test_search_escapes_quotes_and_backslashes() -> None:
    provider, requests = _provider({"files": {"files": []}})

    provider.list_folders(credentials=CREDENTIALS, query="O'Brien \\ plans")

    assert _params(requests[0])["q"] == f"name contains 'O\\'Brien \\\\ plans' and {FOLDER}"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"location": "trash"},
        {"parent_id": "x' or '1'='1"},
        {"parent_id": "a b"},
    ],
)
def test_invalid_input_is_refused_before_calling_google(kwargs) -> None:
    provider, requests = _provider({})

    with pytest.raises(ValueError):
        provider.list_folders(credentials=CREDENTIALS, **kwargs)
    assert requests == []


FOLDER_TYPE = "application/vnd.google-apps.folder"


def _answers(status: int, body: dict) -> GoogleDriveProvider:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    return GoogleDriveProvider(
        client=httpx.Client(transport=transport),
        oauth_client=lambda: OAuthClientCredentials("id", "secret"),
    )


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (200, {"id": "f", "mimeType": FOLDER_TYPE, "trashed": False}, True),
        (200, {"id": "f", "mimeType": FOLDER_TYPE, "trashed": True}, False),
        (200, {"id": "f", "mimeType": "application/pdf"}, False),
        (404, {"error": "not found"}, False),
    ],
)
def test_can_open_folder(status, body, expected) -> None:
    provider = _answers(status, body)

    assert provider.can_open_folder(credentials=CREDENTIALS, folder_id="f") is expected


def test_a_limit_at_google_is_not_a_missing_folder() -> None:
    with pytest.raises(GoogleDriveAPIError):
        _answers(403, {"error": "rate limit"}).can_open_folder(
            credentials=CREDENTIALS, folder_id="f"
        )


def test_ended_access_says_what_to_do() -> None:
    expired = {"access_token": "old", "refresh_token": "r", "expires_at": 1}

    with pytest.raises(GoogleDriveAccessEndedError, match="Reconnect the folder"):
        _answers(400, {"error": "invalid_grant"}).list_items(
            credentials=expired, root_external_id="f"
        )
