from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class ConnectorFolder:
    external_id: str
    parent_external_id: str | None
    name: str
    display_path: str
    provider_mime_type: str
    trashed: bool
    provider_metadata: dict[str, Any]


@dataclass(frozen=True)
class AccessEntry:
    """Who can open a file: a `user` or `group` by email, a `domain`, or `anyone`."""

    kind: str
    value: str = ""
    expires_at: datetime | None = None


@dataclass(frozen=True)
class ConnectorFile:
    external_id: str
    parent_external_id: str | None
    name: str
    display_path: str
    provider_mime_type: str
    content_mime_type: str
    version: str | None
    checksum: str | None
    external_modified_at: datetime | None
    trashed: bool
    provider_metadata: dict[str, Any]
    # None when the connected account may not see who can open the file.
    access: tuple[AccessEntry, ...] | None = None


@dataclass(frozen=True)
class DownloadedConnectorFile:
    content: bytes
    mime_type: str


class ConnectorProvider(Protocol):
    provider: str
    scopes: tuple[str, ...]

    def authorization_url(self, *, state: str) -> str: ...

    def exchange_code(self, code: str, *, redirect_uri: str | None = None) -> dict[str, Any]: ...

    def list_items(
        self, *, credentials: dict[str, Any], root_external_id: str
    ) -> tuple[dict[str, Any], list[ConnectorFolder], list[ConnectorFile]]: ...

    def download(
        self, *, credentials: dict[str, Any], file: ConnectorFile
    ) -> tuple[dict[str, Any], DownloadedConnectorFile]: ...

    def can_open_folder(self, *, credentials: dict[str, Any], folder_id: str) -> bool: ...

    def account_id(self, credentials: dict[str, Any]) -> str | None: ...

    def revoke(self, credentials: dict[str, Any]) -> bool: ...
