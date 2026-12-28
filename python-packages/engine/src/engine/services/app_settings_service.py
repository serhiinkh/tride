"""Apps that admins turn on and set up in Tride (D-097). Google Drive is the first one."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.connectors import GOOGLE_DRIVE_PROVIDER
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.connectors.google_drive import (
    GoogleDriveConfigurationError,
    OAuthClientCredentials,
    google_drive_redirect_uri,
)
from engine.models import AppSetting
from engine.repositories import ConnectedSourceRepository

_GOOGLE_CLIENT_ID = re.compile(r"[\w-]+\.apps\.googleusercontent\.com")


class AppManagedByServerError(RuntimeError):
    """The server configuration sets this app up, so the page cannot change it."""


class AppSettingsInvalidError(ValueError):
    pass


@dataclass(frozen=True)
class GoogleDriveAppDTO:
    status: Literal["not_set_up", "on", "off"]
    managed_by_server: bool
    client_id: str
    redirect_uri: str
    connected_folders: int


class AppSettingsService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def google_drive(self) -> GoogleDriveAppDTO:
        server = _server_client()
        saved = None if server else self._saved()
        return GoogleDriveAppDTO(
            status="on"
            if server or (saved and saved.enabled)
            else "off"
            if saved
            else "not_set_up",
            managed_by_server=server is not None,
            client_id=server.client_id if server else saved.client_id if saved else "",
            redirect_uri=google_drive_redirect_uri(),
            connected_folders=ConnectedSourceRepository(self._session).count_with_access(
                GOOGLE_DRIVE_PROVIDER
            ),
        )

    def google_drive_is_on(self) -> bool:
        if _server_client():
            return True
        saved = self._saved()
        return saved is not None and saved.enabled

    def google_drive_client(self) -> OAuthClientCredentials:
        """Also while Drive is off, because ending somebody's access can need it."""
        if server := _server_client():
            return server
        saved = self._saved()
        if saved is None:
            raise GoogleDriveConfigurationError("Google Drive is not set up.")
        try:
            secret = decrypt_text(saved.encrypted_client_secret)
        except InvalidToken as error:
            raise GoogleDriveConfigurationError(
                "The saved Google Drive client secret cannot be read. "
                "An administrator has to enter it again."
            ) from error
        return OAuthClientCredentials(client_id=saved.client_id, client_secret=secret)

    def save_google_drive(
        self, *, enabled: bool, client_id: str, client_secret: str | None, user_id: UUID
    ) -> GoogleDriveAppDTO:
        """Without a new secret, the saved one stays. It belongs to one client ID."""
        if _server_client():
            raise AppManagedByServerError(
                "Google Drive is set in the server configuration. Change it there."
            )
        client_id = client_id.strip()
        client_secret = (client_secret or "").strip()
        if not _GOOGLE_CLIENT_ID.fullmatch(client_id):
            raise AppSettingsInvalidError(
                "The client ID must end with .apps.googleusercontent.com."
            )
        saved = self._saved()
        if not client_secret and (saved is None or saved.client_id != client_id):
            raise AppSettingsInvalidError("Enter the client secret of this client ID.")
        if saved is None:
            saved = AppSetting(app=GOOGLE_DRIVE_PROVIDER)
            self._session.add(saved)
        saved.enabled = enabled
        saved.client_id = client_id
        if client_secret:
            saved.encrypted_client_secret = encrypt_text(client_secret)
        saved.updated_by_user_id = user_id
        self._session.commit()
        return self.google_drive()

    def _saved(self) -> AppSetting | None:
        return self._session.get(AppSetting, GOOGLE_DRIVE_PROVIDER)


def _server_client() -> OAuthClientCredentials | None:
    settings = get_settings()
    client_id = settings.google_drive_client_id.strip()
    client_secret = settings.google_drive_client_secret.strip()
    if not client_id or not client_secret:
        return None
    return OAuthClientCredentials(client_id=client_id, client_secret=client_secret)
