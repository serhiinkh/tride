"""Reads the tickets of the added Jira projects, for the worker.

Every member's own account is asked which tickets it sees, and that answer decides what the person
sees in Tride (D-110). A ticket is read once, with the first account that finds it. Tride saves its
title, facts, description and connections, not the comments.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from sqlalchemy.orm import Session

from engine.cards import CardDraft, Named, NamedLink
from engine.connectors.jira import (
    JIRA_PROVIDER,
    TICKETS_PER_REQUEST,
    JiraAccessEndedError,
    JiraAPIError,
    JiraBusyError,
    JiraProject,
    JiraProvider,
    JiraTicket,
)
from engine.ingestion.sections import find_mentions
from engine.models import TicketSource
from engine.queues import get_queue
from engine.readers import ACCESS_VALID_FOR
from engine.repositories import (
    CardRepository,
    ChatMessageRepository,
    ConnectedAccountRepository,
    ProjectMemberRepository,
    TicketSourceRepository,
    TicketTextRepository,
)
from engine.services.app_settings_service import AppSettingsService
from engine.services.card_service import CardService
from engine.services.jira_account_service import (
    JiraAccess,
    JiraAccountMissingError,
    JiraAccountService,
)
from engine.services.ticket_text_service import TicketTextService

log = logging.getLogger(__name__)

# Due sources are looked for every 30 minutes. With the same time here, that look would come just
# too early and every second one would find nothing.
SYNC_EVERY = timedelta(minutes=25)
# Pub/Sub gives a job 10 minutes, so a large project is read in several.
_JOB_SECONDS = 240
_CLAIM = timedelta(minutes=15)
# Jira's search can be a little behind its tickets.
_OVERLAP = timedelta(minutes=10)
_NO_ACCOUNT = "Nobody in this project has a Jira account connected that can open it."
_FAILED = "The last sync failed. Tride tries again."

# Jira shows a link on both tickets, in words that a site can change. Only one side is saved.
_KINDS = {"blocks": "blocks", "is caused by": "caused_by"}
_OTHER_SIDE = {"is blocked by", "causes"}
_TICKET_ADDRESS = re.compile(r"/browse/([A-Z][A-Z0-9_]*-\d+)")


class _SourceRemoved(Exception):
    pass


class JiraSyncService:
    def __init__(self, session: Session, *, provider: JiraProvider | None = None) -> None:
        self._session = session
        self._apps = AppSettingsService(session)
        self._provider = provider or JiraProvider(oauth_client=self._apps.jira_client)
        self._accounts = JiraAccountService(session, provider=self._provider)
        self._saved_accounts = ConnectedAccountRepository(session)
        self._sources = TicketSourceRepository(session)
        self._cards = CardRepository(session)
        self._card_service = CardService(session)
        self._texts = TicketTextRepository(session)
        self._text_service = TicketTextService(session, provider=self._provider)

    def enqueue_due(self) -> None:
        if not self._apps.jira_is_on():
            return
        now = _now()
        for source in self._sources.lock_due(JIRA_PROVIDER, now):
            source.next_sync_at = now + SYNC_EVERY
            self._enqueue(source.id)
        self._session.commit()

    def sync(self, source_id: UUID, round_started: datetime | None = None) -> None:
        """`round_started` continues a round that did not fit into one job."""
        if not self._apps.jira_is_on():
            return
        source = self._sources.lock(source_id)
        now = _now()
        if source is None:
            self._session.rollback()
            return
        if source.claimed_until is not None and source.claimed_until > now:
            # The worker that has it starts another round at its end.
            source.next_sync_at = now
            self._session.commit()
            return
        source.claimed_until = now + _CLAIM
        if round_started is None:
            round_started = now
            source.next_sync_at = now + SYNC_EVERY
        self._session.commit()
        try:
            self._run(source_id, round_started, _clock() + _JOB_SECONDS)
        except _SourceRemoved:
            self._session.rollback()
        except Exception as error:
            self._session.rollback()
            source = self._sources.lock(source_id)
            if source is None:
                self._session.rollback()
                return
            source.claimed_until = None
            if not isinstance(error, JiraBusyError):
                source.status = "error"
                source.last_error = _FAILED
            self._session.commit()
            raise

    def _run(self, source_id: UUID, round_started: datetime, deadline: float) -> None:
        source = self._locked(source_id)
        client_id = self._apps.jira_client().client_id
        read_until = dict(source.read_until)
        # Whoever waited longest comes first, so that a stopped round helps the next one.
        waiting = sorted(
            (read_until.get(str(user_id), ""), user_id)
            for user_id in self._sources.members_with_account(source, client_id)
        )
        self._session.commit()

        start = round_started.isoformat()
        is_read = any(until >= start for until, _ in waiting)
        first_error: Exception | None = None
        for until, user_id in waiting:
            if until >= start:
                continue
            if _clock() > deadline:
                self._continue_later(source_id, round_started)
                return
            try:
                is_complete, can_open = self._read_as(
                    source_id, user_id, datetime.fromisoformat(until) if until else None, deadline
                )
            except JiraBusyError:
                raise
            except (JiraAccessEndedError, JiraAccountMissingError):
                continue
            except (JiraAPIError, httpx.HTTPError) as error:
                log.warning("one account could not read Jira source %s", source_id, exc_info=True)
                self._session.rollback()
                first_error = first_error or error
                continue
            if not is_complete:
                self._continue_later(source_id, round_started)
                return
            is_read = is_read or can_open
            source = self._locked(source_id)
            source.read_until = {**source.read_until, str(user_id): start}
            self._session.commit()
        if not is_read and first_error is not None:
            raise first_error
        self._finish(source_id, round_started, is_read)

    def _read_as(
        self, source_id: UUID, user_id: UUID, until: datetime | None, deadline: float
    ) -> tuple[bool, bool]:
        """If everything was read in time, and if this account can open the Jira project."""
        source = self._locked(source_id)
        site_id, external_id = source.site_id, source.external_id
        self._session.commit()
        access = self._accounts.access(user_id)
        if site_id not in {site.id for site in access.sites}:
            self._save_seen(source_id, user_id, access, set())
            return True, False
        credentials = access.credentials
        with self._accounts.noticing_the_end(user_id, access):
            project = self._provider.project(credentials, site_id, external_id)
            if project is None:
                self._save_seen(source_id, user_id, access, set())
                return True, False
            if until is not None:
                changed = self._provider.tickets(
                    credentials,
                    site_id,
                    external_id,
                    changed_within=_now() - until + _OVERLAP,
                )
                for batch in _batches(changed):
                    self._save_tickets(source_id, project, batch)
            seen = self._provider.visible_ticket_ids(credentials, site_id, external_id)
            missing = sorted(seen - self._with_text(source_id), key=int, reverse=True)
            is_complete = True
            for number in range(0, len(missing), TICKETS_PER_REQUEST):
                if _clock() > deadline:
                    is_complete = False
                    break
                ids = missing[number : number + TICKETS_PER_REQUEST]
                found = self._provider.tickets_by_id(credentials, site_id, ids)
                self._save_tickets(source_id, project, found)
        self._save_seen(source_id, user_id, access, seen)
        return is_complete, True

    def _known(self, source_id: UUID) -> dict[str, UUID]:
        """Saved cards by the id of their ticket."""
        cards = self._sources.card_ids(source_id)
        self._session.commit()
        return {_ticket_id(external_id): card_id for external_id, card_id in cards.items()}

    def _with_text(self, source_id: UUID) -> set[str]:
        """Tickets from before Tride saved descriptions are read again."""
        ids = self._texts.ids_with_text(source_id)
        return {
            ticket_id for ticket_id, card_id in self._known(source_id).items() if card_id in ids
        }

    def _save_tickets(
        self, source_id: UUID, project: JiraProject, tickets: Iterable[JiraTicket]
    ) -> None:
        source = self._locked(source_id)
        source.key, source.name = project.key[:255], project.name[:512]
        self._cards.lock_connections(source.project_id)
        saved: list[UUID] = []
        names: set[str] = set()
        for ticket in tickets:
            # A ticket can move to another Jira project between two requests.
            if ticket.project_id != source.external_id:
                continue
            draft = _draft(source, ticket)
            before = self._cards.lock_by_source(source.project_id, draft.source, draft.external_id)
            names |= {*draft.names, *(before.names if before is not None else [])}
            card_id = self._card_service.save(source.project_id, draft)
            self._text_service.save(card_id, draft.title, ticket)
            saved.append(card_id)
        self._card_service.link_mentions(source.project_id, saved, names=names)
        self._session.commit()

    def _save_seen(
        self, source_id: UUID, user_id: UUID, access: JiraAccess, ticket_ids: set[str]
    ) -> None:
        source = self._locked(source_id)
        self._cards.lock_connections(source.project_id)
        # The person can disconnect or change the account while Jira answers.
        account = self._saved_accounts.find(user_id, JIRA_PROVIDER, lock=True)
        if account is None or account.external_id != access.account_id:
            self._session.rollback()
            raise JiraAccountMissingError()
        # By source and not by a list of ids, because PostgreSQL takes at most 65,535 values.
        cards = self._sources.card_ids(source_id)
        seen = [i for name, i in cards.items() if _ticket_id(name) in ticket_ids]
        self._sources.replace_seen(source_id, user_id, seen, _now())
        self._session.commit()

    def _finish(self, source_id: UUID, round_started: datetime, is_read: bool) -> None:
        now = _now()
        source = self._locked(source_id)
        self._cards.lock_connections(source.project_id)
        # Deleted or moved in Jira, or nobody here may see them any more.
        gone = list(
            self._sources.unseen_cards(
                source_id, seen_after=now - ACCESS_VALID_FOR, before=round_started
            )
        )
        ChatMessageRepository(self._session).forget_sources(source.project_id, gone)
        for card_id in gone:
            self._card_service.delete(card_id)
        if not is_read and self._is_left_behind(source):
            self._sources.delete(source)
            self._session.commit()
            return
        source.status = "active" if is_read else "error"
        source.last_error = None if is_read else _NO_ACCOUNT
        if is_read:
            source.last_sync_at = now
        source.claimed_until = None
        if source.next_sync_at <= now:
            self._enqueue(source_id)
        self._text_service.enqueue_if_needed(source_id)
        self._session.commit()

    def _is_left_behind(self, source: TicketSource) -> bool:
        """Nobody can see it any more, so nobody could remove it either. Its last tickets went
        after `ACCESS_VALID_FOR`, which gives people that time to connect their account again."""
        added_by = source.added_by_user_id
        if added_by and ProjectMemberRepository(self._session).find(source.project_id, added_by):
            return False
        return not self._sources.card_ids(source.id)

    def _continue_later(self, source_id: UUID, round_started: datetime) -> None:
        source = self._locked(source_id)
        source.claimed_until = None
        self._enqueue(source_id, round_started=round_started.isoformat())
        self._text_service.enqueue_if_needed(source_id)
        self._session.commit()

    def _locked(self, source_id: UUID) -> TicketSource:
        source = self._sources.lock(source_id)
        if source is None:
            raise _SourceRemoved()
        source.claimed_until = _now() + _CLAIM
        return source

    def _enqueue(self, source_id: UUID, **more: str) -> None:
        payload = {"source_id": str(source_id), **more}
        get_queue().enqueue_with(self._session, "jira_source_sync_job", payload)


def _clock() -> float:
    return time.monotonic()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ticket_id(external_id: str) -> str:
    """A card's id starts with the site."""
    return external_id.rpartition(":")[2]


def _batches(tickets: Iterable[JiraTicket]) -> Iterable[list[JiraTicket]]:
    batch: list[JiraTicket] = []
    for ticket in tickets:
        batch.append(ticket)
        if len(batch) == TICKETS_PER_REQUEST:
            yield batch
            batch = []
    if batch:
        yield batch


def _draft(source: TicketSource, ticket: JiraTicket) -> CardDraft:
    own_name = ticket.key.lower()
    text = "\n".join([ticket.title, ticket.description, *(c.text for c in ticket.comments)])
    links = [
        NamedLink(name=link.ticket_key.lower(), kind=_KINDS[link.words.lower()])
        for link in ticket.links
        if link.words.lower() in _KINDS
    ]
    if ticket.parent_key:
        links.append(NamedLink(name=ticket.parent_key.lower(), kind="part_of"))
    mentions = find_mentions("", text) | {key.lower() for key in _TICKET_ADDRESS.findall(text)}
    mentions |= {link.name for link in links}
    mentions |= {
        link.ticket_key.lower() for link in ticket.links if link.words.lower() not in _OTHER_SIDE
    }
    people = []
    if ticket.assignee_id and ticket.assignee:
        people = [Named(key=ticket.assignee_id, name=ticket.assignee[:512])]
    return CardDraft(
        source=JIRA_PROVIDER,
        external_id=f"{source.site_id}:{ticket.id}",
        kind="ticket",
        ticket_source_id=source.id,
        title=f"{ticket.key} {ticket.title}",
        summary=ticket_facts(ticket),
        url=f"{source.site_url}/browse/{ticket.key}",
        status=ticket.status[:128] or None,
        place=Named(key=f"{source.site_id}:{source.external_id}", name=source.name),
        people=people,
        topics=list(ticket.labels),
        names=[own_name],
        mentions=sorted(mentions - {own_name}),
        links=links,
        happened_at=ticket.updated_at,
        date_precision="day" if ticket.updated_at else None,
        connections=None,
    )


def ticket_facts(ticket: JiraTicket) -> str:
    facts = [
        ticket.kind,
        f"Priority {ticket.priority}" if ticket.priority else "",
        f"Assigned to {ticket.assignee}" if ticket.assignee else "Not assigned",
        f"Due {ticket.due_on}" if ticket.due_on else "",
        "Done" if ticket.is_done and ticket.status.lower() != "done" else "",
    ]
    return ". ".join(fact for fact in facts if fact)
