from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from engine.config import get_settings
from engine.connectors.base import (
    AccessEntry,
    ChangePosition,
    ConnectorChange,
    ConnectorFile,
    ConnectorFolder,
    DownloadedConnectorFile,
)
from engine.names import single_line


GOOGLE_DRIVE_PROVIDER = "google_drive"
GOOGLE_DRIVE_SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)
GOOGLE_FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
# Google's answers when the client was deleted, turned off or has another secret.
_CLIENT_ERRORS = ("invalid_client", "deleted_client", "disabled_client", "unauthorized_client")
_DRIVE_URL = "https://www.googleapis.com/drive/v3"

_PERMISSION_FIELDS = "type,emailAddress,domain,expirationTime,deleted,view"

_EXPORTS: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
    "application/vnd.google-apps.drawing": ("image/png", ".png"),
}


# Where the in-app folder browser lists folders from (SI-006).
BROWSE_LOCATIONS = ("my_drive", "shared_with_me", "shared_drives")
_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
_BROWSE_PAGE_SIZE = 100
# A longer log means a long break. Listing the folder is then simpler than reading all of it.
_MAX_CHANGE_PAGES = 20


@dataclass(frozen=True)
class DriveFolderEntry:
    """An entry shown in the browser. Only folders can be connected; files are
    listed inside folders so people recognise them. A shared drive is listed as
    a folder whose ID is the drive ID, which Drive also accepts as its root."""

    id: str
    name: str
    shared_drive: bool = False
    is_folder: bool = True


class GoogleDriveConfigurationError(RuntimeError):
    pass


class GoogleDriveAPIError(RuntimeError):
    pass


class GoogleDriveAccessEndedError(GoogleDriveAPIError):
    """Google no longer accepts the saved access. Only a new approval helps."""

    def __init__(self) -> None:
        super().__init__(
            "Google no longer accepts this connection. Reconnect the folder to keep syncing."
        )


class GoogleDriveChangesLostError(GoogleDriveAPIError):
    """Google does not accept the saved place in the change log any more."""


@dataclass(frozen=True)
class OAuthClientCredentials:
    client_id: str
    client_secret: str = field(repr=False)


def _server_oauth_client() -> OAuthClientCredentials:
    settings = get_settings()
    for value, name in (
        (settings.google_drive_client_id, "GOOGLE_DRIVE_CLIENT_ID"),
        (settings.google_drive_client_secret, "GOOGLE_DRIVE_CLIENT_SECRET"),
    ):
        if not value:
            raise GoogleDriveConfigurationError(f"{name} must be configured")
    return OAuthClientCredentials(
        client_id=settings.google_drive_client_id,
        client_secret=settings.google_drive_client_secret,
    )


def google_drive_redirect_uri() -> str:
    settings = get_settings()
    if settings.google_drive_redirect_uri:
        return settings.google_drive_redirect_uri
    # Through the web origin, so the popup's cookies are the app's cookies.
    return f"{settings.web_base_url.rstrip('/')}/v1/connectors/google-drive/callback"


class GoogleAccess:
    """Access that a person gives Tride to their Google account.

    `oauth_client` is asked only when Google needs it, and again each time, so a change
    by an admin applies right away. Without it, the server configuration is used."""

    scopes: tuple[str, ...]
    extra_authorization: dict[str, str] = {}

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        oauth_client: Callable[[], OAuthClientCredentials] = _server_oauth_client,
    ) -> None:
        self._client = client or httpx.Client(timeout=30)
        self._oauth_client = oauth_client

    def authorization_url(self, *, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._oauth_client().client_id,
                "redirect_uri": google_drive_redirect_uri(),
                "response_type": "code",
                "scope": " ".join(self.scopes),
                "access_type": "offline",
                # People may need another account than the one they are signed in with.
                "prompt": "select_account consent",
                "state": state,
                **self.extra_authorization,
            }
        )
        return f"{_AUTH_URL}?{query}"

    def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> dict[str, Any]:
        oauth_client = self._oauth_client()
        response = self._client.post(
            _TOKEN_URL,
            data={
                "code": code,
                "client_id": oauth_client.client_id,
                "client_secret": oauth_client.client_secret,
                "redirect_uri": redirect_uri or google_drive_redirect_uri(),
                "grant_type": "authorization_code",
            },
        )
        data = self._json_or_error(response, "exchange Google Drive OAuth code")
        return self._with_expiry(data)

    def client_is_refused(self) -> bool:
        """Whether Google refuses the client itself, so that no connection can work. Google
        checks the client before the login, so a made-up login is enough to ask."""
        oauth_client = self._oauth_client()
        response = self._client.post(
            _TOKEN_URL,
            data={
                "client_id": oauth_client.client_id,
                "client_secret": oauth_client.client_secret,
                "refresh_token": "tride-client-check",
                "grant_type": "refresh_token",
            },
            timeout=10,
        )
        return response.status_code in (400, 401) and any(
            f'"{error}"' in response.text for error in _CLIENT_ERRORS
        )

    def revoke(self, credentials: dict[str, Any]) -> bool:
        """Revoke Tride's Drive access at Google. Revoking ends the whole grant
        for this user and OAuth client, so callers do this only when no other
        source relies on it. Returns False if Google refused; a token that is
        already invalid counts as revoked."""
        token = credentials.get("refresh_token") or credentials.get("access_token")
        if not token:
            return True
        response = self._client.post(_REVOKE_URL, data={"token": token})
        if response.status_code == 200:
            return True
        if response.status_code == 400 and "invalid_token" in response.text:
            return True
        return False

    def _fresh_credentials(self, credentials: dict[str, Any]) -> dict[str, Any]:
        expires_at = credentials.get("expires_at")
        if not expires_at:
            return credentials
        expires = datetime.fromtimestamp(float(expires_at), tz=timezone.utc)
        if expires > datetime.now(timezone.utc) + timedelta(minutes=2):
            return credentials
        refresh_token = credentials.get("refresh_token")
        if not refresh_token:
            return credentials
        oauth_client = self._oauth_client()
        response = self._client.post(
            _TOKEN_URL,
            data={
                "client_id": oauth_client.client_id,
                "client_secret": oauth_client.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if response.status_code == 400 and "invalid_grant" in response.text:
            raise GoogleDriveAccessEndedError()
        data = self._json_or_error(response, "refresh Google Drive token")
        refreshed = {**credentials, **self._with_expiry(data)}
        if "refresh_token" not in refreshed:
            refreshed["refresh_token"] = refresh_token
        return refreshed

    def _headers(self, credentials: dict[str, Any]) -> dict[str, str]:
        return {"Authorization": f"Bearer {credentials['access_token']}"}

    @staticmethod
    def _json_or_error(response: httpx.Response, action: str) -> dict[str, Any]:
        if response.status_code >= 400:
            raise GoogleDriveAPIError(
                f"failed to {action}: {response.status_code} {response.text[:500]}"
            )
        data = response.json()
        if not isinstance(data, dict):
            raise GoogleDriveAPIError(f"failed to {action}: invalid JSON response")
        return data

    @staticmethod
    def _with_expiry(data: dict[str, Any]) -> dict[str, Any]:
        if "expires_in" not in data:
            return data
        return {
            **data,
            "expires_at": (
                datetime.now(timezone.utc) + timedelta(seconds=int(data["expires_in"]))
            ).timestamp(),
        }


class GoogleDriveProvider(GoogleAccess):
    provider = GOOGLE_DRIVE_PROVIDER
    scopes = GOOGLE_DRIVE_SCOPES
    extra_authorization = {"include_granted_scopes": "true"}

    def account_id(self, credentials: dict[str, Any]) -> str | None:
        """A stable ID of the Google account, the same for every grant it gives."""
        response = self._client.get(
            f"{_DRIVE_URL}/about",
            headers=self._headers(self._fresh_credentials(credentials)),
            params={"fields": "user(permissionId)"},
        )
        user = self._json_or_error(response, "identify the Google account").get("user") or {}
        return user.get("permissionId")

    def account_email(self, credentials: dict[str, Any]) -> str | None:
        response = self._client.get(
            f"{_DRIVE_URL}/about",
            headers=self._headers(self._fresh_credentials(credentials)),
            params={"fields": "user(emailAddress)"},
        )
        user = self._json_or_error(response, "identify the Google account").get("user") or {}
        return user.get("emailAddress")

    def list_folders(
        self,
        *,
        credentials: dict[str, Any],
        location: str = "my_drive",
        parent_id: str | None = None,
        query: str | None = None,
        page_token: str | None = None,
    ) -> tuple[list[DriveFolderEntry], str | None]:
        """List folders for the in-app browser: inside `parent_id`, at the top
        of a location, or matching `query` by name anywhere."""
        if location not in BROWSE_LOCATIONS:
            raise ValueError(f"unknown location: {location}")
        if parent_id is not None and not _DRIVE_ID.match(parent_id):
            raise ValueError("invalid folder id")
        credentials = self._fresh_credentials(credentials)
        if location == "shared_drives" and parent_id is None and not query:
            return self._list_shared_drives(credentials, page_token)

        folder_filter = f"mimeType = '{GOOGLE_FOLDER_MIME_TYPE}' and trashed = false"
        params: dict[str, Any] = {
            "fields": "nextPageToken,files(id,name,mimeType)",
            "pageSize": _BROWSE_PAGE_SIZE,
            "pageToken": page_token,
            "orderBy": "folder,name_natural",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "corpora": "allDrives",
        }
        if query:
            params["q"] = f"name contains '{_escape_query(query.strip())}' and {folder_filter}"
        elif parent_id is not None:
            # Inside a folder: files too, so the contents are recognisable.
            params["q"] = f"'{parent_id}' in parents and trashed = false"
        elif location == "shared_with_me":
            params["q"] = f"sharedWithMe = true and {folder_filter}"
            params["corpora"] = "user"
        else:
            params["q"] = "'root' in parents and trashed = false"
            params["corpora"] = "user"
        response = self._client.get(
            f"{_DRIVE_URL}/files", headers=self._headers(credentials), params=params
        )
        payload = self._json_or_error(response, "list Google Drive folders")
        folders = [
            DriveFolderEntry(
                id=str(item["id"]),
                name=str(item.get("name") or item["id"]),
                is_folder=item.get("mimeType") == GOOGLE_FOLDER_MIME_TYPE,
            )
            for item in payload.get("files", [])
        ]
        return folders, payload.get("nextPageToken")

    def _list_shared_drives(
        self, credentials: dict[str, Any], page_token: str | None
    ) -> tuple[list[DriveFolderEntry], str | None]:
        response = self._client.get(
            f"{_DRIVE_URL}/drives",
            headers=self._headers(credentials),
            params={
                "fields": "nextPageToken,drives(id,name)",
                "pageSize": _BROWSE_PAGE_SIZE,
                "pageToken": page_token,
            },
        )
        payload = self._json_or_error(response, "list Google shared drives")
        drives = [
            DriveFolderEntry(id=str(d["id"]), name=str(d.get("name") or d["id"]), shared_drive=True)
            for d in payload.get("drives", [])
        ]
        return drives, payload.get("nextPageToken")

    def list_items(
        self, *, credentials: dict[str, Any], root_external_id: str
    ) -> tuple[dict[str, Any], list[ConnectorFolder], list[ConnectorFile]]:
        credentials = self._fresh_credentials(credentials)
        root = self._get_metadata(credentials, root_external_id)
        root_name = single_line(root.get("name") or "Google Drive folder")
        pending_folders: list[tuple[str, str]] = [(root_external_id, "")]
        folders: list[ConnectorFolder] = []
        files: list[ConnectorFile] = []

        while pending_folders:
            folder_id, folder_path = pending_folders.pop(0)
            page_token: str | None = None
            while True:
                response = self._client.get(
                    f"{_DRIVE_URL}/files",
                    headers=self._headers(credentials),
                    params={
                        "q": f"'{folder_id}' in parents and trashed = false",
                        "corpora": "allDrives",
                        "fields": (
                            "nextPageToken,files(id,name,mimeType,modifiedTime,"
                            "md5Checksum,version,trashed,webViewLink,size,driveId,"
                            f"permissions({_PERMISSION_FIELDS}))"
                        ),
                        "pageSize": 1000,
                        "pageToken": page_token,
                        "supportsAllDrives": "true",
                        "includeItemsFromAllDrives": "true",
                    },
                )
                payload = self._json_or_error(response, "list Google Drive files")
                for item in payload.get("files", []):
                    item_name = single_line(str(item.get("name") or item["id"]))
                    item_mime = str(item.get("mimeType") or "application/octet-stream")
                    if item_mime == GOOGLE_FOLDER_MIME_TYPE:
                        child_path = _join_display_path(folder_path, item_name)
                        folders.append(
                            ConnectorFolder(
                                external_id=str(item["id"]),
                                parent_external_id=folder_id,
                                name=item_name,
                                display_path=f"/{root_name}{child_path}",
                                provider_mime_type=item_mime,
                                trashed=bool(item.get("trashed", False)),
                                provider_metadata={
                                    "webViewLink": item.get("webViewLink"),
                                    "size": item.get("size"),
                                },
                            )
                        )
                        pending_folders.append((item["id"], child_path))
                        continue
                    connector_file = self._to_connector_file(
                        item,
                        parent_external_id=folder_id,
                        display_path=f"/{root_name}{folder_path}",
                    )
                    if connector_file is not None:
                        access = self._access(credentials, item)
                        files.append(replace(connector_file, access=access))
                page_token = payload.get("nextPageToken")
                if not page_token:
                    break

        return credentials, folders, files

    def change_position(
        self, *, credentials: dict[str, Any], root_external_id: str
    ) -> tuple[dict[str, Any], ChangePosition]:
        """Where the change log of this folder ends now."""
        credentials = self._fresh_credentials(credentials)
        drive_id = self._get_metadata(credentials, root_external_id).get("driveId")
        response = self._client.get(
            f"{_DRIVE_URL}/changes/startPageToken",
            headers=self._headers(credentials),
            params={"supportsAllDrives": "true", **({"driveId": drive_id} if drive_id else {})},
        )
        data = self._json_or_error(response, "find the end of the Google Drive change log")
        return credentials, ChangePosition(str(data["startPageToken"]), drive_id)

    def list_changes(
        self, *, credentials: dict[str, Any], position: ChangePosition, known_ids: set[str]
    ) -> tuple[dict[str, Any], list[ConnectorChange] | None, ChangePosition]:
        """What changed since `position`, in the whole Drive of this account or in one shared
        drive. None instead of a list means that only a full listing can tell."""
        credentials = self._fresh_credentials(credentials)
        params = {
            "fields": (
                "nextPageToken,newStartPageToken,changes(changeType,removed,fileId,"
                "file(id,name,mimeType,parents,modifiedTime,md5Checksum,version,trashed,driveId,"
                f"permissions({_PERMISSION_FIELDS})))"
            ),
            "pageSize": 1000,
            "includeRemoved": "true",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if position.drive_id:
            params["driveId"] = position.drive_id
        token = position.token
        changes: list[ConnectorChange] = []
        for _ in range(_MAX_CHANGE_PAGES):
            response = self._client.get(
                f"{_DRIVE_URL}/changes",
                headers=self._headers(credentials),
                params={**params, "pageToken": token},
            )
            if response.status_code in (400, 404, 410) or (
                response.status_code == 403 and "LimitExceeded" not in response.text
            ):
                raise GoogleDriveChangesLostError(
                    f"Google refused the change log: {response.status_code} {response.text[:200]}"
                )
            payload = self._json_or_error(response, "read the Google Drive change log")
            for entry in payload.get("changes", []):
                if entry.get("changeType") == "drive":
                    # Its members or settings changed, which can touch every file in it.
                    if position.drive_id:
                        return credentials, None, position
                    continue
                changes.append(self._to_change(credentials, entry, known_ids))
            if "newStartPageToken" in payload:
                end = replace(position, token=str(payload["newStartPageToken"]))
                return credentials, changes, end
            token = payload["nextPageToken"]
        return credentials, None, position

    def _to_change(
        self, credentials: dict[str, Any], entry: dict[str, Any], known_ids: set[str]
    ) -> ConnectorChange:
        external_id = str(entry["fileId"])
        item = entry.get("file")
        if entry.get("removed") or not item or item.get("trashed"):
            return ConnectorChange(external_id, removed=True)
        parents = tuple(str(parent) for parent in item.get("parents") or ())
        if item.get("mimeType") == GOOGLE_FOLDER_MIME_TYPE:
            name = single_line(str(item.get("name") or external_id))
            return ConnectorChange(external_id, False, name, parents, is_folder=True)
        file = self._to_connector_file(
            item, parent_external_id=parents[0] if parents else "", display_path=""
        )
        # The list can need a request of its own, and only saved files have one to compare with.
        if file is not None and external_id in known_ids:
            file = replace(file, access=self._access(credentials, item))
        return ConnectorChange(external_id, False, file.name if file else "", parents, file=file)

    def download(
        self, *, credentials: dict[str, Any], file: ConnectorFile
    ) -> tuple[dict[str, Any], DownloadedConnectorFile]:
        credentials = self._fresh_credentials(credentials)
        if file.provider_mime_type in _EXPORTS:
            mime_type, _ = _EXPORTS[file.provider_mime_type]
            response = self._client.get(
                f"{_DRIVE_URL}/files/{file.external_id}/export",
                headers=self._headers(credentials),
                params={"mimeType": mime_type, "supportsAllDrives": "true"},
            )
        else:
            response = self._client.get(
                f"{_DRIVE_URL}/files/{file.external_id}",
                headers=self._headers(credentials),
                params={"alt": "media", "supportsAllDrives": "true"},
            )
        if response.status_code >= 400:
            raise GoogleDriveAPIError(
                f"failed to download Google Drive file {file.external_id}: "
                f"{response.status_code} {response.text[:500]}"
            )
        return credentials, DownloadedConnectorFile(
            content=response.content,
            mime_type=file.content_mime_type,
        )

    def _access(
        self, credentials: dict[str, Any], item: dict[str, Any]
    ) -> tuple[AccessEntry, ...] | None:
        """Who can open the file, or None if this account may not see that. Drive leaves the
        list out for files in shared drives, so those need a request of their own."""
        if item.get("driveId"):
            permissions = self._list_permissions(credentials, str(item["id"]))
        else:
            permissions = item.get("permissions")
        return None if permissions is None else _access_entries(permissions)

    def _list_permissions(
        self, credentials: dict[str, Any], file_id: str
    ) -> list[dict[str, Any]] | None:
        permissions: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params = {
                "fields": f"nextPageToken,permissions({_PERMISSION_FIELDS})",
                "pageSize": 100,
                "supportsAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            response = self._client.get(
                f"{_DRIVE_URL}/files/{file_id}/permissions",
                headers=self._headers(credentials),
                params=params,
            )
            # Drive also answers 403 when Tride asks too often. That says nothing about access.
            if response.status_code == 404 or (
                response.status_code == 403 and "LimitExceeded" not in response.text
            ):
                return None
            data = self._json_or_error(response, "read who can open a Google Drive file")
            permissions.extend(data.get("permissions") or [])
            page_token = data.get("nextPageToken")
            if not page_token:
                return permissions

    def can_open_folder(self, *, credentials: dict[str, Any], folder_id: str) -> bool:
        """Whether this Google account can open the folder. Drive answers 404 both for a
        missing file and for one the account may not see."""
        response = self._request_metadata(self._fresh_credentials(credentials), folder_id)
        if response.status_code == 404:
            return False
        folder = self._json_or_error(response, "read Google Drive folder metadata")
        return folder.get("mimeType") == GOOGLE_FOLDER_MIME_TYPE and not folder.get("trashed")

    def _get_metadata(self, credentials: dict[str, Any], file_id: str) -> dict[str, Any]:
        response = self._request_metadata(credentials, file_id)
        return self._json_or_error(response, "read Google Drive folder metadata")

    def _request_metadata(self, credentials: dict[str, Any], file_id: str) -> httpx.Response:
        return self._client.get(
            f"{_DRIVE_URL}/files/{file_id}",
            headers=self._headers(credentials),
            params={
                "fields": "id,name,mimeType,trashed,driveId",
                "supportsAllDrives": "true",
            },
        )

    def _to_connector_file(
        self,
        item: dict[str, Any],
        *,
        parent_external_id: str,
        display_path: str,
    ) -> ConnectorFile | None:
        provider_mime_type = str(item.get("mimeType") or "application/octet-stream")
        content_mime_type = provider_mime_type
        name = single_line(str(item.get("name") or item["id"]))
        if provider_mime_type in _EXPORTS:
            content_mime_type, extension = _EXPORTS[provider_mime_type]
            name = _with_extension(name, extension)
        elif provider_mime_type.startswith("application/vnd.google-apps."):
            return None

        modified = _parse_google_datetime(item.get("modifiedTime"))
        return ConnectorFile(
            external_id=str(item["id"]),
            parent_external_id=parent_external_id,
            name=name,
            display_path=display_path,
            provider_mime_type=provider_mime_type,
            content_mime_type=content_mime_type,
            version=str(item["version"]) if item.get("version") is not None else None,
            checksum=item.get("md5Checksum"),
            external_modified_at=modified,
            trashed=bool(item.get("trashed", False)),
            provider_metadata={
                "webViewLink": item.get("webViewLink"),
                "size": item.get("size"),
                "original_name": item.get("name"),
            },
        )


def _access_entries(permissions: list[dict[str, Any]]) -> tuple[AccessEntry, ...]:
    entries: dict[tuple[str, str], AccessEntry] = {}
    for permission in permissions:
        # A `view` entry covers only a published copy or the file's name.
        if permission.get("deleted") or permission.get("view"):
            continue
        kind = str(permission.get("type"))
        if kind in ("user", "group"):
            value = str(permission.get("emailAddress") or "").strip().lower()
        elif kind == "domain":
            value = str(permission.get("domain") or "").strip().lower()
        elif kind == "anyone":
            value = ""
        else:
            continue
        if kind != "anyone" and not value:
            continue
        expires_at = _parse_google_datetime(permission.get("expirationTime"))
        known = entries.get((kind, value))
        # The same person can be listed twice, once from a folder. The longer access counts.
        if known and (known.expires_at is None or (expires_at and expires_at <= known.expires_at)):
            continue
        entries[kind, value] = AccessEntry(kind, value, expires_at)
    return tuple(entries.values())


def _escape_query(value: str) -> str:
    """Escape a value for a single-quoted Drive query string."""
    return value.replace("\\", "\\\\").replace("'", "\\'")[:200]


def _join_display_path(parent: str, child: str) -> str:
    return f"{parent}/{child}" if parent else f"/{child}"


def _with_extension(name: str, extension: str) -> str:
    if Path(name).suffix.lower() == extension:
        return name
    return f"{name}{extension}"


def _parse_google_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    raw = str(value)
    if raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    return datetime.fromisoformat(raw)
