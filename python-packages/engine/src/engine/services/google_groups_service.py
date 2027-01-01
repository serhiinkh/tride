"""Google Groups, so that people see files that are shared with a group they are in (D-099).

Optional. A Google Workspace administrator connects it once for all projects. Tride asks only for
groups that a connected file is shared with, and saves who is in them.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from engine.connectors import (
    GOOGLE_DRIVE_PROVIDER,
    GOOGLE_GROUPS_SCOPE,
    GoogleDriveAccessEndedError,
    GoogleGroupsAPIOffError,
    GoogleGroupsForbiddenError,
    GoogleGroupsProvider,
)
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.models import GroupConnection
from engine.queues import get_queue
from engine.repositories import AccessGroupRepository, ConnectedSourceRepository
from engine.services.app_settings_service import AppSettingsService

log = logging.getLogger(__name__)

GOOGLE = "google"
GOOGLE_GROUPS_JOB = "google_groups_job"
# Shorter than an hour, because a check comes some minutes after this time.
CHECK_AFTER = timedelta(minutes=50)


@dataclass(frozen=True)
class GoogleGroupsDTO:
    status: Literal["not_connected", "connected", "error"]
    account_email: str | None
    last_error: str | None
    checked_at: datetime | None
    # Groups that connected files are shared with, in all projects.
    groups: int
    unreadable_groups: int


class GoogleGroupsService:
    def __init__(self, session: Session, *, provider: GoogleGroupsProvider | None = None) -> None:
        self._session = session
        self._groups = AccessGroupRepository(session)
        self._apps = AppSettingsService(session)
        self._provider = provider or GoogleGroupsProvider(
            oauth_client=self._apps.google_drive_client
        )

    def state(self) -> GoogleGroupsDTO:
        connection = self._groups.connection(GOOGLE)
        return GoogleGroupsDTO(
            status="not_connected"
            if connection is None
            else "error"
            if connection.last_error
            else "connected",
            account_email=connection.account_email if connection else None,
            last_error=connection.last_error if connection else None,
            checked_at=connection.checked_at if connection else None,
            groups=len(self._groups.shared_groups()),
            unreadable_groups=self._groups.count_unreadable() if connection else 0,
        )

    def connect(self, credentials: dict[str, Any], *, user_id: UUID) -> None:
        """Google lets people leave out a permission, so this checks what was given."""
        if GOOGLE_GROUPS_SCOPE not in str(credentials.get("scope") or "").split():
            raise GoogleGroupsForbiddenError()
        email = self._provider.email_of(credentials)
        credentials = self._provider.check(credentials)
        connection = self._groups.connection(GOOGLE, lock=True)
        if connection is None:
            connection = GroupConnection(provider=GOOGLE)
            self._groups.add_connection(connection)
        connection.account_email = email
        connection.encrypted_credentials = _encrypt(credentials)
        connection.connected_by_user_id = user_id
        connection.last_error = None
        connection.checked_at = None
        self._session.commit()
        get_queue().enqueue(GOOGLE_GROUPS_JOB, {})

    def disconnect(self) -> None:
        """Files shared only through a group are hidden right away."""
        connection = self._groups.connection(GOOGLE, lock=True)
        if connection is None:
            return
        credentials = _decrypt(connection)
        self._groups.forget_all(connection)
        # Google ends everything this account gave Tride, also its connected folders. With
        # folders left Tride only deletes its copy of the access.
        may_revoke = (
            ConnectedSourceRepository(self._session).count_with_access(GOOGLE_DRIVE_PROVIDER) == 0
        )
        self._session.commit()
        if may_revoke and credentials:
            try:
                self._provider.revoke(credentials)
            except Exception:
                log.warning("could not revoke the access to Google Groups")

    def enqueue_if_due(self) -> None:
        """Also right after a sync finds a new group, so nobody waits for the next round."""
        if self._groups.connection(GOOGLE) is None:
            return
        due = datetime.now(timezone.utc) - CHECK_AFTER
        if self._groups.is_due(GOOGLE, checked_before=due) or self._groups.has_new_groups():
            get_queue().enqueue(GOOGLE_GROUPS_JOB, {})

    def refresh(self) -> None:
        """Read the members of all groups again. If Google does not answer, the saved members
        and the time of the last check stay, and the files are hidden after 7 days."""
        connection = self._groups.connection(GOOGLE)
        if connection is None or not self._apps.google_drive_is_on():
            return
        used = connection.encrypted_credentials
        credentials = _decrypt(connection)
        emails = self._groups.shared_groups()
        # Reading many groups takes a while, so no transaction stays open meanwhile.
        self._session.commit()
        now = datetime.now(timezone.utc)
        error: str | None = None
        found: dict[str, set[tuple[str, str]] | None] = {}
        try:
            if credentials is None:
                raise GoogleDriveAccessEndedError()
            credentials = self._provider.check(credentials)
            for email in emails:
                found[email] = self._provider.members(credentials, email)
        except GoogleDriveAccessEndedError:
            error = "Google no longer accepts this connection. Connect groups again."
        except (GoogleGroupsAPIOffError, GoogleGroupsForbiddenError) as exc:
            error = str(exc)
        except Exception:
            log.warning("could not read Google Groups", exc_info=True)
            return

        connection = self._groups.connection(GOOGLE, lock=True)
        # Disconnected or connected again in between.
        if connection is None or connection.encrypted_credentials != used:
            self._session.rollback()
            return
        connection.last_error = error
        if error is None:
            for email, members in found.items():
                self._groups.save_group(email, members, now)
            self._groups.forget_unused_groups()
            connection.checked_at = now
            connection.encrypted_credentials = _encrypt(credentials)
        self._session.commit()


def _encrypt(credentials: dict[str, Any]) -> str:
    # The ID token names the person and is not needed again.
    kept = {key: value for key, value in credentials.items() if key != "id_token"}
    return encrypt_text(json.dumps(kept))


def _decrypt(connection: GroupConnection) -> dict[str, Any] | None:
    try:
        return json.loads(decrypt_text(connection.encrypted_credentials))
    except Exception:
        # Encrypted with a key that this server no longer has.
        return None
