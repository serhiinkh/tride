"""Ends Tride's access at a connector provider once nothing uses it."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from engine.connectors import GOOGLE_DRIVE_PROVIDER, ConnectorProvider, GoogleDriveProvider
from engine.connectors.crypto import decrypt_text
from engine.models import ConnectedSource
from engine.repositories import AccessGroupRepository, ConnectedSourceRepository
from engine.services.app_settings_service import AppSettingsService

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StoredAccess:
    """A copy of what a source stored, kept while the source itself is removed."""

    provider: str
    owner_user_id: UUID
    account_id: str | None
    encrypted_credentials: str


class ConnectorAccessService:
    """Take a copy with `stored_access`, remove the credentials, commit, then `release`.

    Revoking ends the whole grant of one provider account, for every source and
    every Tride user that connected it, so it waits until no source uses that
    account."""

    def __init__(
        self, session: Session, *, providers: dict[str, ConnectorProvider] | None = None
    ) -> None:
        self._session = session
        self._sources = ConnectedSourceRepository(session)
        self._providers = providers

    @staticmethod
    def stored_access(sources: Iterable[ConnectedSource]) -> list[StoredAccess]:
        return [
            StoredAccess(
                provider=source.provider,
                owner_user_id=source.owner_user_id,
                account_id=source.provider_metadata.get("account_id"),
                encrypted_credentials=source.encrypted_credentials,
            )
            for source in sources
            if source.encrypted_credentials
        ]

    def account_id(self, provider_name: str, credentials: dict[str, Any]) -> str | None:
        """Which provider account the credentials belong to, or None if it cannot say."""
        try:
            return self._provider(provider_name).account_id(credentials)
        except Exception:
            log.warning("could not identify the %s account", provider_name)
            return None

    def release(self, accesses: Iterable[StoredAccess]) -> None:
        """Best effort: a failure is logged and never undoes the removal."""
        tried: set[str] = set()
        for access in accesses:
            try:
                self._release(access, tried)
            except Exception:
                log.warning(
                    "could not revoke %s access for user=%s", access.provider, access.owner_user_id
                )

    def _release(self, access: StoredAccess, tried: set[str]) -> None:
        credentials = json.loads(decrypt_text(access.encrypted_credentials))
        # Folders connected together share one token.
        token = credentials.get("refresh_token") or credentials.get("access_token")
        if not token or token in tried:
            return
        tried.add(token)
        account_id = access.account_id or self.account_id(access.provider, credentials)
        if self._sources.is_account_in_use(
            provider=access.provider, account_id=account_id, owner_user_id=access.owner_user_id
        ):
            return
        if self._reads_groups(access.provider, credentials):
            return
        if self._provider(access.provider).revoke(credentials):
            log.info("revoked %s access for user=%s", access.provider, access.owner_user_id)
        else:
            log.warning(
                "%s refused to revoke access for user=%s", access.provider, access.owner_user_id
            )

    def _reads_groups(self, provider_name: str, credentials: dict[str, Any]) -> bool:
        """The same Google account can also read groups for Tride, and revoking ends that too."""
        connection = AccessGroupRepository(self._session).connection("google")
        if connection is None:
            return False
        try:
            email = self._provider(provider_name).account_email(credentials)
        except Exception:
            return True
        return email is None or email.lower() == connection.account_email

    def _provider(self, name: str) -> ConnectorProvider:
        if self._providers is None:
            self._providers = {
                GOOGLE_DRIVE_PROVIDER: GoogleDriveProvider(
                    oauth_client=AppSettingsService(self._session).google_drive_client
                )
            }
        return self._providers[name]
