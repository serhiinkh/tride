"""The Jira projects of a Tride project, as one person sees them.

Adding or removing one changes the project for everybody. Connecting an own account does not, and
is in `JiraAccountService`. Never tell a person about a Jira project that their account cannot
open, also not with a different error."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

import httpx
from sqlalchemy.orm import Session

from engine.connectors.jira import (
    JIRA_PROVIDER,
    JiraAPIError,
    JiraConfigurationError,
    JiraProject,
    JiraProvider,
    JiraSite,
)
from engine.models import Card, TicketSource, TicketText
from engine.queues import get_queue
from engine.readers import all_files
from engine.repositories import (
    CardRepository,
    ChatMessageRepository,
    TicketSourceRepository,
    TicketTextRepository,
)
from engine.services.app_settings_service import AppSettingsService
from engine.services.jira_account_service import JiraAccountMissingError, JiraAccountService
from engine.services.jira_sync_service import ticket_facts
from engine.services.ticket_text_service import MAX_SUMMARY_TRIES, TicketTextService

log = logging.getLogger(__name__)

# As Jira writes a key. Not a part of an address, a branch or a longer name. Keep in step with
# `TICKET_KEY` in apps/web/src/lib/ticketKeys.ts.
_TICKET_KEY = re.compile(r"(?<![\w/-])[A-Z][A-Z0-9_]+-\d+(?![\w-])", re.ASCII)


def ticket_keys(text: str) -> list[str]:
    """What looks like a key, each one once and in order. It can also be "UTF-8"."""
    return list(dict.fromkeys(_TICKET_KEY.findall(text)))


class JiraSourceNotFoundError(LookupError):
    pass


class JiraSourceForbiddenError(PermissionError):
    pass


class JiraOffError(RuntimeError):
    pass


class JiraTicketNameError(ValueError):
    """A key that tickets of two Jira sites have."""


@dataclass(frozen=True)
class JiraSourceDTO:
    id: UUID
    key: str
    name: str
    site_name: str
    url: str
    status: str
    last_error: str | None
    last_sync_at: datetime | None
    ticket_count: int
    can_remove: bool


@dataclass(frozen=True)
class JiraSourcesDTO:
    is_on: bool
    # The project uses Jira, but this person has no working account to see it.
    needs_account: bool
    sources: list[JiraSourceDTO]


@dataclass(frozen=True)
class JiraProjectDTO:
    site_id: str
    site_name: str
    id: str
    key: str
    name: str
    is_added: bool


@dataclass(frozen=True)
class JiraTicketDTO:
    id: UUID
    title: str
    summary: str
    status: str | None
    url: str | None
    updated_at: datetime | None


@dataclass(frozen=True)
class JiraConnectionDTO:
    """`outgoing` when this ticket says it about the other one."""

    kind: str
    outgoing: bool
    title: str
    ticket_id: UUID | None
    file_id: UUID | None


@dataclass(frozen=True)
class JiraCommentDTO:
    author: str
    text: str
    created_at: datetime | None


@dataclass(frozen=True)
class JiraTicketTextDTO:
    """As Jira has it now, in Markdown."""

    ticket: JiraTicketDTO
    labels: list[str]
    description: str
    comments: list[JiraCommentDTO]
    has_more_comments: bool
    # The saved summary is older than this text, and a new one is being written.
    summary_is_coming: bool


@dataclass(frozen=True)
class JiraTicketPageDTO:
    ticket: JiraTicketDTO
    source_id: UUID
    source_name: str
    labels: list[str]
    # As of the last sync, to show until Jira answers.
    description: str
    # None for a ticket with only a title. `summary_is_coming` while a new one is being written.
    summary: str | None
    summary_is_coming: bool
    connections: list[JiraConnectionDTO]


class JiraSourceService:
    """`session` has the person as its reader."""

    def __init__(
        self,
        session: Session,
        *,
        provider: JiraProvider | None = None,
        accounts: JiraAccountService | None = None,
    ) -> None:
        self._session = session
        self._sources = TicketSourceRepository(session)
        self._cards = CardRepository(session)
        self._texts = TicketTextRepository(session)
        self._apps = AppSettingsService(session)
        self._provider = provider or JiraProvider(oauth_client=self._apps.jira_client)
        self._accounts = accounts or JiraAccountService(session, provider=self._provider)
        self._text_service = TicketTextService(session, provider=self._provider)

    def overview(
        self, project_id: UUID, *, user_id: UUID, is_project_owner: bool
    ) -> JiraSourcesDTO:
        rows = self._sources.list_by_project(project_id, JIRA_PROVIDER)
        counts = self._sources.count_visible(project_id)
        return JiraSourcesDTO(
            is_on=self._apps.jira_is_on(),
            needs_account=bool(rows) and self._accounts.state(user_id).status != "connected",
            sources=[
                JiraSourceDTO(
                    id=row.id,
                    key=row.key,
                    name=row.name,
                    site_name=row.site_name,
                    url=f"{row.site_url}/browse/{row.key}",
                    status=row.status,
                    last_error=row.last_error,
                    last_sync_at=row.last_sync_at,
                    ticket_count=counts.get(row.id, 0),
                    can_remove=_can_remove(row, user_id, is_project_owner),
                )
                for row in rows
                if row.id in counts or row.added_by_user_id == user_id
            ],
        )

    def available(self, project_id: UUID, user_id: UUID) -> list[JiraProjectDTO]:
        """Every Jira project that this person's account can open."""
        self._raise_if_off()
        access = self._accounts.access(user_id)
        added = {
            (row.site_id, row.external_id)
            for row in self._sources.list_by_project(project_id, JIRA_PROVIDER)
        }
        # No transaction stays open while Jira answers.
        self._session.commit()
        with self._accounts.noticing_the_end(user_id, access):
            return [
                JiraProjectDTO(
                    site_id=site.id,
                    site_name=site.name or site.url,
                    id=project.id,
                    key=project.key,
                    name=project.name,
                    is_added=(site.id, project.id) in added,
                )
                for site in access.sites
                for project in self._provider.list_projects(access.credentials, site.id)
            ]

    def add(self, project_id: UUID, user_id: UUID, wanted: list[tuple[str, str]]) -> None:
        """`wanted` holds the id of the site and of the Jira project. One that is there already
        stays as it is."""
        self._raise_if_off()
        access = self._accounts.access(user_id)
        sites = {site.id: site for site in access.sites}
        found: list[tuple[JiraSite, JiraProject]] = []
        with self._accounts.noticing_the_end(user_id, access):
            for site_id, external_id in wanted:
                site = sites.get(site_id)
                project = site and self._provider.project(access.credentials, site_id, external_id)
                if site is None or not project:
                    raise JiraSourceNotFoundError(external_id)
                found.append((site, project))
        for site, project in found:
            source_id = uuid4()
            is_new = self._sources.add_if_missing(
                {
                    "id": source_id,
                    "project_id": project_id,
                    "provider": JIRA_PROVIDER,
                    "site_id": site.id,
                    "site_name": (site.name or site.url)[:255],
                    "site_url": site.url.rstrip("/"),
                    "external_id": project.id,
                    "key": project.key[:255],
                    "name": project.name[:512],
                    "added_by_user_id": user_id,
                    "status": "syncing",
                    "next_sync_at": datetime.now(timezone.utc),
                }
            )
            if is_new:
                self._enqueue(source_id)
        self._session.commit()

    def sync_now(self, project_id: UUID, source_id: UUID, user_id: UUID) -> None:
        self._raise_if_off()
        source = self._visible(project_id, source_id, user_id)
        source.status = "syncing"
        source.last_error = None
        self._enqueue(source.id)
        self._session.commit()

    def remove(
        self, project_id: UUID, source_id: UUID, *, user_id: UUID, is_project_owner: bool
    ) -> None:
        """Deletes what Tride saved about its tickets. Nothing changes in Jira."""
        source = self._visible(project_id, source_id, user_id)
        if not _can_remove(source, user_id, is_project_owner):
            raise JiraSourceForbiddenError(
                "Only a project owner or the person who added this Jira project can remove it."
            )
        with all_files(self._session):
            # A worker that saves tickets right now finishes first and then finds no source.
            if self._sources.lock(source_id) is None:
                raise JiraSourceNotFoundError(str(source_id))
            card_ids = list(self._sources.card_ids(source_id).values())
            ChatMessageRepository(self._session).forget_sources(project_id, card_ids)
            self._sources.delete(source)
            self._session.commit()

    def tickets(
        self, project_id: UUID, source_id: UUID, user_id: UUID, *, limit: int, offset: int = 0
    ) -> list[JiraTicketDTO]:
        """Those that this person may see, the newest first."""
        source = self._visible(project_id, source_id, user_id)
        cards = self._sources.list_visible(source, limit=limit, offset=offset)
        return [_ticket(card) for card in cards]

    def find_ticket(self, project_id: UUID, name: str) -> UUID:
        """By its key or its id in Tride."""
        name = name.strip()
        try:
            return UUID(name)
        except ValueError:
            pass
        ids = self._cards.owners_of(project_id, [name.lower()]).get(name.lower(), [])
        tickets = [c for c in self._cards.list_by_ids(project_id, ids) if c.kind == "ticket"]
        if not tickets:
            raise JiraSourceNotFoundError(name)
        if len(tickets) > 1:
            found = ", ".join(f"{card.id} ({card.url})" for card in tickets)
            raise JiraTicketNameError(f"Several tickets have this key. Pass one id: {found}")
        return tickets[0].id

    def tickets_by_key(self, project_id: UUID, keys: Iterable[str]) -> dict[str, JiraTicketDTO]:
        """Those that this person may see. The others are left out without saying why, and so is a
        key that tickets of two Jira sites have."""
        owners = self._cards.owners_of(project_id, {key.lower() for key in keys})
        ids = {card_id for found in owners.values() for card_id in found}
        # A section of a document can also have such a name, for example a decision "D-12".
        cards = {
            card.id: card
            for card in self._cards.list_by_ids(project_id, ids)
            if card.kind == "ticket"
        }
        found = {}
        for key in keys:
            tickets = [cards[i] for i in owners.get(key.lower(), []) if i in cards]
            if len(tickets) == 1:
                found[key] = _ticket(tickets[0])
        return found

    def ticket(self, project_id: UUID, card_id: UUID) -> JiraTicketPageDTO:
        """What Tride saved about one ticket that this person may see."""
        card, source = self._visible_ticket(project_id, card_id)
        rows = self._cards.connections_of(card.id)
        others = {
            other.id: other
            for other in self._cards.list_current(
                project_id, {end for row in rows for end in (row.from_card_id, row.to_card_id)}
            )
        }
        connections = []
        for row in rows:
            outgoing = row.from_card_id == card.id
            other = others.get(row.to_card_id if outgoing else row.from_card_id)
            if other is not None and row.ended_at is None:
                is_ticket = other.kind == "ticket"
                connections.append(
                    JiraConnectionDTO(
                        kind=row.kind,
                        outgoing=outgoing,
                        title=other.title,
                        ticket_id=other.id if is_ticket else None,
                        file_id=other.file_id,
                    )
                )
        connections.sort(key=lambda c: (c.kind == "mentions", c.kind, c.title))
        text = self._texts.get(card.id)
        return JiraTicketPageDTO(
            ticket=_ticket(card),
            source_id=source.id,
            source_name=source.name,
            labels=card.topics,
            description=text.description if text is not None else "",
            summary=text.summary if text is not None else None,
            summary_is_coming=_waits_for_summary(text),
            connections=connections,
        )

    def ticket_text(self, project_id: UUID, card_id: UUID, user_id: UUID) -> JiraTicketTextDTO:
        """Read from Jira with this person's own account, so Jira decides again."""
        self._raise_if_off()
        card, source = self._visible_ticket(project_id, card_id)
        site_id, ticket_id = source.site_id, card.external_id.rpartition(":")[2]
        access = self._accounts.access(user_id)
        if site_id not in {site.id for site in access.sites}:
            raise JiraSourceNotFoundError(str(card_id))
        with self._accounts.noticing_the_end(user_id, access):
            found = self._provider.tickets_by_id(access.credentials, site_id, [ticket_id])
        if not found:
            raise JiraSourceNotFoundError(str(card_id))
        [ticket] = found
        # A moved ticket belongs to another source, which the next sync finds out.
        if ticket.project_id == source.external_id:
            # The card itself changes with the next sync, so search still uses its title.
            if self._text_service.save(card.id, card.title, ticket):
                self._text_service.enqueue_if_needed(source.id)
            self._session.commit()
        return JiraTicketTextDTO(
            ticket=JiraTicketDTO(
                id=card.id,
                title=f"{ticket.key} {ticket.title}",
                summary=ticket_facts(ticket),
                status=ticket.status or None,
                url=f"{source.site_url}/browse/{ticket.key}",
                updated_at=ticket.updated_at,
            ),
            labels=list(ticket.labels),
            description=ticket.description,
            comments=[JiraCommentDTO(c.author, c.text, c.created_at) for c in ticket.comments],
            has_more_comments=ticket.has_more_comments,
            summary_is_coming=_waits_for_summary(self._texts.get(card.id)),
        )

    def read_ticket(
        self, project_id: UUID, name: str, user_id: UUID
    ) -> tuple[JiraTicketPageDTO, JiraTicketTextDTO | None]:
        """What Tride saved, and what Jira says now. The second is None when Jira does not answer.
        `name` is a key or the ticket's id in Tride."""
        page = self.ticket(project_id, self.find_ticket(project_id, name))
        try:
            return page, self.ticket_text(project_id, page.ticket.id, user_id)
        except (
            JiraOffError,
            JiraConfigurationError,
            JiraAccountMissingError,
            JiraAPIError,
            httpx.HTTPError,
        ):
            log.info("a ticket could not be read from Jira", exc_info=True)
            return page, None

    def _visible_ticket(self, project_id: UUID, card_id: UUID) -> tuple[Card, TicketSource]:
        card = self._cards.get(project_id, card_id)
        source = (
            self._sources.get(project_id, card.ticket_source_id)
            if card is not None and card.ticket_source_id is not None
            else None
        )
        if card is None or source is None or source.provider != JIRA_PROVIDER:
            raise JiraSourceNotFoundError(str(card_id))
        return card, source

    def _visible(self, project_id: UUID, source_id: UUID, user_id: UUID) -> TicketSource:
        source = self._sources.get(project_id, source_id)
        if source is None or (
            source.added_by_user_id != user_id
            and source.id not in self._sources.count_visible(project_id)
        ):
            raise JiraSourceNotFoundError(str(source_id))
        return source

    def _enqueue(self, source_id: UUID) -> None:
        get_queue().enqueue_with(
            self._session, "jira_source_sync_job", {"source_id": str(source_id)}
        )

    def _raise_if_off(self) -> None:
        if not self._apps.jira_is_on():
            raise JiraOffError("Jira is turned off.")


def _can_remove(source: TicketSource, user_id: UUID, is_project_owner: bool) -> bool:
    return is_project_owner or source.added_by_user_id == user_id


def _waits_for_summary(text: TicketText | None) -> bool:
    return (
        text is not None
        and text.discussion_hash is not None
        and text.discussion_hash != text.summary_hash
        and text.summary_tries < MAX_SUMMARY_TRIES
    )


def _ticket(card: Card) -> JiraTicketDTO:
    return JiraTicketDTO(card.id, card.title, card.summary, card.status, card.url, card.happened_at)
