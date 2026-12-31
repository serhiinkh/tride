"""A person's own Jira account. Jira decides with it which tickets they see."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Any, Literal
from uuid import UUID

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.connectors.jira import (
    JIRA_PROVIDER,
    JiraAccessEndedError,
    JiraProvider,
    JiraSite,
)
from engine.models import ConnectedAccount
from engine.queues import get_queue
from engine.repositories import ConnectedAccountRepository, TicketSourceRepository
from engine.services.app_settings_service import AppSettingsService


class JiraAccountMissingError(RuntimeError):
    """The person has no account connected, or it belongs to an earlier Jira app."""

    def __init__(self) -> None:
        super().__init__("Connect your Jira account first.")


class JiraSiteMissingError(RuntimeError):
    """The person allowed no Jira site, or left out a permission."""


@dataclass(frozen=True)
class JiraAccountDTO:
    is_on: bool
    status: Literal["not_connected", "connected", "error"]
    name: str | None
    sites: list[str]
    last_error: str | None


@dataclass(frozen=True)
class JiraAccess:
    account_id: str
    sites: list[JiraSite]
    credentials: dict[str, Any]


class JiraAccountService:
    def __init__(self, session: Session, *, provider: JiraProvider | None = None) -> None:
        self._session = session
        self._accounts = ConnectedAccountRepository(session)
        self._sources = TicketSourceRepository(session)
        self._apps = AppSettingsService(session)
        self._provider = provider or JiraProvider(oauth_client=self._apps.jira_client)

    def state(self, user_id: UUID) -> JiraAccountDTO:
        app = self._apps.jira()
        account = self._accounts.find(user_id, JIRA_PROVIDER)
        if account is None:
            return JiraAccountDTO(app.status == "on", "not_connected", None, [], None)
        error = account.last_error
        if account.client_id != app.client_id:
            error = "The Jira app of Tride has changed. Connect your account again."
        return JiraAccountDTO(
            is_on=app.status == "on",
            status="error" if error else "connected",
            name=account.name,
            sites=[site["name"] or site["url"] for site in account.sites],
            last_error=error,
        )

    def connect(self, user_id: UUID, code: str) -> None:
        client_id = self._apps.jira_client().client_id
        credentials = self._provider.exchange_code(code)
        sites = self._provider.list_sites(credentials)
        if not sites:
            raise JiraSiteMissingError()
        person = self._provider.account(credentials, sites[0].id)
        account = self._accounts.find(user_id, JIRA_PROVIDER, lock=True)
        if account is None:
            account = ConnectedAccount(user_id=user_id, provider=JIRA_PROVIDER)
            self._accounts.add(account)
        elif account.external_id != person.id:
            self._sources.forget_seen(JIRA_PROVIDER, user_id)
        account.client_id = client_id
        account.external_id = person.id
        account.name = person.name[:255]
        account.sites = [asdict(site) for site in sites]
        account.encrypted_credentials = _encrypt(credentials)
        account.last_error = None
        # So the person soon sees the tickets of their projects.
        for source_id in self._sources.ids_of_member(JIRA_PROVIDER, user_id):
            get_queue().enqueue_with(
                self._session, "jira_source_sync_job", {"source_id": str(source_id)}
            )
        self._session.commit()

    def access(self, user_id: UUID) -> JiraAccess:
        """Access that works now. Commits, because a renewed one must never be lost."""
        # Atlassian accepts a refresh token once, so two processes must not renew it together.
        account = self._accounts.find(user_id, JIRA_PROVIDER, lock=True)
        if account is None or account.client_id != self._apps.jira_client().client_id:
            self._session.commit()
            raise JiraAccountMissingError()
        if account.last_error:
            self._session.commit()
            raise JiraAccessEndedError()
        try:
            saved = _decrypt(account.encrypted_credentials)
            fresh = self._provider.fresh_credentials(saved)
        except JiraAccessEndedError as error:
            account.last_error = str(error)
            self._session.commit()
            raise
        if fresh is not saved:
            account.encrypted_credentials = _encrypt(fresh)
        access = JiraAccess(
            account.external_id, [JiraSite(**site) for site in account.sites], fresh
        )
        self._session.commit()
        return access

    @contextmanager
    def noticing_the_end(self, user_id: UUID, access: JiraAccess) -> Iterator[None]:
        """Around requests with `access`. Saves on the account when Jira refuses it."""
        try:
            yield
        except JiraAccessEndedError as error:
            self._session.rollback()
            account = self._accounts.find(user_id, JIRA_PROVIDER, lock=True)
            # Not when the person connected again meanwhile.
            if account is not None and (
                _decrypt(account.encrypted_credentials) == access.credentials
            ):
                account.last_error = str(error)
            self._session.commit()
            raise

    def disconnect(self, user_id: UUID) -> None:
        """Atlassian documents no way for an app to end its access, so Tride deletes its copy."""
        account = self._accounts.find(user_id, JIRA_PROVIDER, lock=True)
        if account is not None:
            self._accounts.delete(account)
            self._sources.forget_seen(JIRA_PROVIDER, user_id)
            self._session.commit()


def _encrypt(credentials: dict[str, Any]) -> str:
    return encrypt_text(json.dumps(credentials))


def _decrypt(saved: str) -> dict[str, Any]:
    try:
        return json.loads(decrypt_text(saved))
    except InvalidToken as error:
        # `CONNECTOR_TOKEN_SECRET` was changed, so only a new sign-in helps.
        raise JiraAccessEndedError() from error
