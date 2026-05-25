from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from engine.config import get_settings
from engine.connectors.base import ConnectorFile, ConnectorFolder, DownloadedConnectorFile


GOOGLE_DRIVE_PROVIDER = "google_drive"
GOOGLE_DRIVE_SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)
GOOGLE_FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_DRIVE_URL = "https://www.googleapis.com/drive/v3"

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


class GoogleDriveConfigurationError(RuntimeError):
    pass


class GoogleDriveAPIError(RuntimeError):
    pass


class GoogleDriveProvider:
    provider = GOOGLE_DRIVE_PROVIDER
    scopes = GOOGLE_DRIVE_SCOPES

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=30)
        self._settings = get_settings()

    def authorization_url(self, *, state: str) -> str:
        client_id = self._require(self._settings.google_drive_client_id, "GOOGLE_DRIVE_CLIENT_ID")
        redirect_uri = self._redirect_uri()
        query = urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(self.scopes),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
            }
        )
        return f"{_AUTH_URL}?{query}"

    def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> dict[str, Any]:
        response = self._client.post(
            _TOKEN_URL,
            data={
                "code": code,
                "client_id": self._require(
                    self._settings.google_drive_client_id, "GOOGLE_DRIVE_CLIENT_ID"
                ),
                "client_secret": self._require(
                    self._settings.google_drive_client_secret,
                    "GOOGLE_DRIVE_CLIENT_SECRET",
                ),
                "redirect_uri": redirect_uri or self._redirect_uri(),
                "grant_type": "authorization_code",
            },
        )
        data = self._json_or_error(response, "exchange Google Drive OAuth code")
        return self._with_expiry(data)

    def list_items(
        self, *, credentials: dict[str, Any], root_external_id: str
    ) -> tuple[dict[str, Any], list[ConnectorFolder], list[ConnectorFile]]:
        credentials = self._fresh_credentials(credentials)
        root = self._get_metadata(credentials, root_external_id)
        root_name = root.get("name") or "Google Drive folder"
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
                            "md5Checksum,version,trashed,webViewLink,size)"
                        ),
                        "pageSize": 1000,
                        "pageToken": page_token,
                        "supportsAllDrives": "true",
                        "includeItemsFromAllDrives": "true",
                    },
                )
                payload = self._json_or_error(response, "list Google Drive files")
                for item in payload.get("files", []):
                    item_name = str(item.get("name") or item["id"])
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
                        files.append(connector_file)
                page_token = payload.get("nextPageToken")
                if not page_token:
                    break

        return credentials, folders, files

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
        response = self._client.post(
            _TOKEN_URL,
            data={
                "client_id": self._require(
                    self._settings.google_drive_client_id, "GOOGLE_DRIVE_CLIENT_ID"
                ),
                "client_secret": self._require(
                    self._settings.google_drive_client_secret,
                    "GOOGLE_DRIVE_CLIENT_SECRET",
                ),
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        data = self._json_or_error(response, "refresh Google Drive token")
        refreshed = {**credentials, **self._with_expiry(data)}
        if "refresh_token" not in refreshed:
            refreshed["refresh_token"] = refresh_token
        return refreshed

    def _get_metadata(self, credentials: dict[str, Any], file_id: str) -> dict[str, Any]:
        response = self._client.get(
            f"{_DRIVE_URL}/files/{file_id}",
            headers=self._headers(credentials),
            params={
                "fields": "id,name,mimeType,trashed",
                "supportsAllDrives": "true",
            },
        )
        return self._json_or_error(response, "read Google Drive folder metadata")

    def _to_connector_file(
        self,
        item: dict[str, Any],
        *,
        parent_external_id: str,
        display_path: str,
    ) -> ConnectorFile | None:
        provider_mime_type = str(item.get("mimeType") or "application/octet-stream")
        content_mime_type = provider_mime_type
        name = str(item.get("name") or item["id"])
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

    def _headers(self, credentials: dict[str, Any]) -> dict[str, str]:
        return {"Authorization": f"Bearer {credentials['access_token']}"}

    def _redirect_uri(self) -> str:
        configured = self._settings.google_drive_redirect_uri
        if configured:
            return configured
        return f"{self._settings.api_base_url.rstrip('/')}/v1/connectors/google-drive/callback"

    @staticmethod
    def _require(value: str, name: str) -> str:
        if not value:
            raise GoogleDriveConfigurationError(f"{name} must be configured")
        return value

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
