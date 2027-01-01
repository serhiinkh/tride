"""Apps that admins turn on and set up in Tride (D-097). For now Google Drive and Jira."""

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
from engine.connectors.jira import JIRA_PROVIDER, JiraConfigurationError, jira_redirect_uri
from engine.models import AppSetting
from engine.repositories import ConnectedAccountRepository, ConnectedSourceRepository

_GOOGLE_CLIENT_ID = re.compile(r"[\w-]+\.apps\.googleusercontent\.com")
_JIRA_CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{16,100}")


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


@dataclass(frozen=True)
class JiraAppDTO:
    status: Literal["not_set_up", "on", "off"]
    client_id: str
    redirect_uri: str
    connected_accounts: int


class AppSettingsService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def google_drive(self) -> GoogleDriveAppDTO:
        server = _server_client()
        saved = None if server else self._saved(GOOGLE_DRIVE_PROVIDER)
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
        saved = self._saved(GOOGLE_DRIVE_PROVIDER)
        return saved is not None and saved.enabled

    def google_drive_client(self) -> OAuthClientCredentials:
        """Also while Drive is off, because ending somebody's access can need it."""
        if server := _server_client():
            return server
        saved = self._saved(GOOGLE_DRIVE_PROVIDER)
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
        self._save(GOOGLE_DRIVE_PROVIDER, enabled, client_id, client_secret, user_id)
        return self.google_drive()

    def jira(self) -> JiraAppDTO:
        saved = self._saved(JIRA_PROVIDER)
        return JiraAppDTO(
            status="not_set_up" if saved is None else "on" if saved.enabled else "off",
            client_id=saved.client_id if saved else "",
            redirect_uri=jira_redirect_uri(),
            connected_accounts=ConnectedAccountRepository(self._session).count(
                JIRA_PROVIDER, saved.client_id
            )
            if saved
            else 0,
        )

    def jira_is_on(self) -> bool:
        saved = self._saved(JIRA_PROVIDER)
        return saved is not None and saved.enabled

    def jira_client(self) -> OAuthClientCredentials:
        saved = self._saved(JIRA_PROVIDER)
        if saved is None:
            raise JiraConfigurationError("Jira is not set up.")
        try:
            secret = decrypt_text(saved.encrypted_client_secret)
        except InvalidToken as error:
            raise JiraConfigurationError(
                "The saved Jira client secret cannot be read. "
                "An administrator has to enter it again."
            ) from error
        return OAuthClientCredentials(client_id=saved.client_id, client_secret=secret)

    def save_jira(
        self, *, enabled: bool, client_id: str, client_secret: str | None, user_id: UUID
    ) -> JiraAppDTO:
        """Without a new secret, the saved one stays. It belongs to one client ID."""
        client_id = client_id.strip()
        if not _JIRA_CLIENT_ID.fullmatch(client_id):
            raise AppSettingsInvalidError(
                "This is not a client ID. Copy it from Settings of your app at Atlassian."
            )
        self._save(JIRA_PROVIDER, enabled, client_id, (client_secret or "").strip(), user_id)
        return self.jira()

    def _save(
        self, app: str, enabled: bool, client_id: str, client_secret: str, user_id: UUID
    ) -> None:
        saved = self._saved(app)
        if not client_secret and (saved is None or saved.client_id != client_id):
            raise AppSettingsInvalidError("Enter the client secret of this client ID.")
        if saved is None:
            saved = AppSetting(app=app)
            self._session.add(saved)
        saved.enabled = enabled
        saved.client_id = client_id
        if client_secret:
            saved.encrypted_client_secret = encrypt_text(client_secret)
        saved.updated_by_user_id = user_id
        self._session.commit()

    def _saved(self, app: str) -> AppSetting | None:
        return self._session.get(AppSetting, app)


def _server_client() -> OAuthClientCredentials | None:
    settings = get_settings()
    client_id = settings.google_drive_client_id.strip()
    client_secret = settings.google_drive_client_secret.strip()
    if not client_id or not client_secret:
        return None
    return OAuthClientCredentials(client_id=client_id, client_secret=client_secret)
