"""The text of tickets: saves it, writes summaries and prepares it for search.

For the worker, whose session has no reader. Only `save` and `enqueue_if_needed` are also used
when a person opens a ticket. A summary is made from one ticket and has the
readers of that ticket. No transaction stays open while Jira or a model answers.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from sqlalchemy.orm import Session

from engine.connectors.jira import (
    JIRA_PROVIDER,
    JiraAccessEndedError,
    JiraAPIError,
    JiraBusyError,
    JiraProvider,
    JiraTicket,
)
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.models import Card, TicketChunk, TicketText
from engine.providers import get_embedding_provider, get_llm_provider
from engine.providers.base import EmbeddingProvider, LLMProvider
from engine.providers.usage_context import usage_context
from engine.queues import get_queue
from engine.readers import ACCESS_VALID_FOR
from engine.repositories import (
    CardRepository,
    EmbeddingStateRepository,
    TicketTextRepository,
)
from engine.services.app_settings_service import AppSettingsService
from engine.services.jira_account_service import JiraAccountMissingError, JiraAccountService

log = logging.getLogger(__name__)

MAX_SUMMARY_TRIES = 3
_MAX_DESCRIPTION_CHARS = 20_000
_MAX_COMMENTS_CHARS = 40_000
_CHUNK_CHARS = 2_000
_INDEX_AT_ONCE = 20
# Pub/Sub gives a job 10 minutes.
_JOB_SECONDS = 240
_CLAIM = timedelta(minutes=15)

_SUMMARY_PROMPT = (
    "You summarize one ticket of an issue tracker for a teammate who has not read it. Write "
    "Markdown. Start with one or two sentences on the problem or task. Then leave an empty line "
    "and give 1-5 bullet points, each one short sentence that starts with a bold name of one to "
    "three words, like '- **Decided:** Refunds stay manual until March.' When the ticket has "
    "little content, write only one or two sentences. Cover what was decided "
    "and by whom, what was tried, and what is still open, but only where the ticket says it. "
    "When comments disagree, the newest counts, and say that it changed. Leave out the status, "
    "priority and assignee, which are shown beside the summary. No headings, tables, links or "
    "images. Do not start with phrases like 'This ticket'. Output only the summary.\n\n"
    + DOCUMENT_RULE
)


class _NotReadableError(LookupError):
    pass


class TicketTextService:
    def __init__(
        self,
        session: Session,
        *,
        provider: JiraProvider | None = None,
        embedding: EmbeddingProvider | None = None,
        llm: LLMProvider | None = None,
    ) -> None:
        self._session = session
        self._apps = AppSettingsService(session)
        self._provider = provider or JiraProvider(oauth_client=self._apps.jira_client)
        self._accounts = JiraAccountService(session, provider=self._provider)
        self._cards = CardRepository(session)
        self._texts = TicketTextRepository(session)
        self._vectors = EmbeddingStateRepository(session)
        self._embedding = embedding
        self._llm = llm

    def save(self, card_id: UUID, title: str, ticket: JiraTicket) -> bool:
        """`title` is the one of the card. True when the ticket now needs a new summary. The
        caller commits, and calls `enqueue_if_needed` after its last ticket."""
        text_hash = _hash(title, ticket.description, None)
        self._texts.add_if_missing(
            {"card_id": card_id, "description": ticket.description, "text_hash": text_hash}
        )
        row = self._texts.lock(card_id)
        assert row is not None
        discussion_hash = _discussion_hash(ticket)
        is_changed = discussion_hash != row.discussion_hash
        if is_changed:
            row.discussion_hash = discussion_hash
            row.summary_tries = 0
        if discussion_hash is None:
            row.summary = row.summary_hash = None
        row.description = ticket.description
        row.text_hash = _hash(title, ticket.description, row.summary)
        self._session.flush()
        return is_changed and discussion_hash is not None

    def enqueue_if_needed(self, source_id: UUID) -> None:
        if self._texts.has_waiting(source_id, MAX_SUMMARY_TRIES):
            get_queue().enqueue_with(
                self._session, "ticket_text_job", {"source_id": str(source_id)}
            )

    def prepare(self, source_id: UUID) -> None:
        """Search comes first, because it is fast. A summary is then added to it."""
        deadline = _clock() + _JOB_SECONDS
        is_complete = (
            self._index(source_id, deadline)
            and self._summarize(source_id, deadline)
            and self._index(source_id, deadline)
        )
        if not is_complete:
            self.enqueue_if_needed(source_id)
            self._session.commit()

    def _index(self, source_id: UUID, deadline: float) -> bool:
        """False when the time ran out."""
        while True:
            if _clock() > deadline:
                return False
            rows = self._texts.lock_not_indexed(source_id, _now(), _INDEX_AT_ONCE)
            claimed = self._claim(rows)
            if not claimed:
                return True
            card_ids = [card.id for card, _ in claimed]
            try:
                self._index_some(claimed)
            except Exception:
                # The job is tried again and must find them.
                self._release(card_ids)
                raise

    def _index_some(self, claimed: list[tuple[Card, TicketText]]) -> None:
        project_id = claimed[0][0].project_id
        parts = {
            card.id: split_ticket(card.title, row.description, row.summary) for card, row in claimed
        }
        hashes = {card.id: row.text_hash for card, row in claimed}
        texts = [text for card, _ in claimed for text in parts[card.id]]
        used = self._vectors.active()
        # No transaction stays open while the model answers.
        self._session.commit()
        with usage_context(project_id, "document.embed"):
            embedding = self._embedding or get_embedding_provider(used)
            vectors = iter(embedding.embed(texts))
        self._vectors.hold(used)
        others = {}
        for card, _ in claimed:
            chunks = [
                TicketChunk(
                    project_id=project_id,
                    card_id=card.id,
                    ordinal=ordinal,
                    content=text,
                )
                for ordinal, text in enumerate(parts[card.id])
            ]
            for chunk in chunks:
                if used.in_columns:
                    chunk.embedding = next(vectors)
                else:
                    others[chunk] = next(vectors)
            row = self._texts.lock(card.id)
            # Deleted while the model answered.
            if row is None:
                continue
            row.claimed_until = None
            # Changed meanwhile, so the next step of the loop does it again.
            if row.text_hash == hashes[card.id]:
                self._texts.replace_chunks(card.id, chunks)
                row.indexed_hash = row.text_hash
        if others:
            self._vectors.save(TicketChunk, used, {c.id: v for c, v in others.items() if c.id})
        self._session.commit()

    def _summarize(self, source_id: UUID, deadline: float) -> bool:
        """False when the time ran out."""
        if not self._apps.jira_is_on():
            return True
        while True:
            if _clock() > deadline:
                return False
            rows = self._texts.lock_not_summarized(source_id, _now(), 1, MAX_SUMMARY_TRIES)
            claimed = self._claim(rows)
            if not claimed:
                break
            [(card, _)] = claimed
            card_id = card.id
            try:
                self._summarize_one(card)
            except (JiraBusyError, _NotReadableError):
                # Neither the ticket nor the model is at fault. The claim ends by itself, and a
                # later sync tries again.
                self._session.rollback()
                log.info("ticket %s could not be read for its summary", card_id)
            except Exception:  # noqa: BLE001 -- the other tickets can still work
                log.warning("ticket %s got no summary", card_id, exc_info=True)
                self._session.rollback()
                if (row := self._texts.lock(card_id)) is not None:
                    # The claim stays, so that the tries are not used up in one short outage.
                    row.summary_tries += 1
                self._session.commit()
        return True

    def _summarize_one(self, card: Card) -> None:
        ticket = self._read(card)
        discussion_hash = _discussion_hash(ticket)
        summary = None
        if discussion_hash is not None:
            with usage_context(card.project_id, "document.summarize"):
                answer = (self._llm or get_llm_provider()).generate(
                    _SUMMARY_PROMPT, _summary_text(ticket)
                )
            summary = answer.strip()
            if not summary:
                raise ValueError("the model returned an empty summary")
        row = self._texts.lock(card.id)
        if row is not None:
            row.claimed_until = None
            row.summary = summary
            # What was really read. A newer text comes with the next sync.
            row.discussion_hash = row.summary_hash = discussion_hash
            row.summary_tries = 0
            row.text_hash = _hash(card.title, row.description, summary)
        self._session.commit()

    def _read(self, card: Card) -> JiraTicket:
        """From Jira, because comments are not saved."""
        site_id, _, ticket_id = card.external_id.rpartition(":")
        user_ids = self._texts.readers_with_account(
            card, JIRA_PROVIDER, self._apps.jira_client().client_id, _now() - ACCESS_VALID_FOR
        )
        self._session.commit()
        for user_id in user_ids:
            try:
                access = self._accounts.access(user_id)
                if site_id not in {site.id for site in access.sites}:
                    continue
                with self._accounts.noticing_the_end(user_id, access):
                    found = self._provider.tickets_by_id(access.credentials, site_id, [ticket_id])
            except JiraBusyError:
                raise
            except (
                JiraAccessEndedError,
                JiraAccountMissingError,
                JiraAPIError,
                httpx.HTTPError,
            ):
                log.info("one account could not read ticket %s", card.id)
                self._session.rollback()
                continue
            if found:
                return found[0]
        raise _NotReadableError()

    def _claim(self, rows: list[TicketText]) -> list[tuple[Card, TicketText]]:
        claimed = []
        for row in rows:
            row.claimed_until = _now() + _CLAIM
            if (card := self._cards.find(row.card_id)) is not None:
                claimed.append((card, row))
        self._session.commit()
        return claimed

    def _release(self, card_ids: list[UUID]) -> None:
        self._session.rollback()
        for card_id in card_ids:
            if (row := self._texts.lock(card_id)) is not None:
                row.claimed_until = None
        self._session.commit()


def split_ticket(title: str, description: str, summary: str | None) -> list[str]:
    """Parts for search. Each one repeats the title, so that it says what it is about."""
    parts = [summary.strip()] if summary and summary.strip() else []
    parts += split_text(description, _CHUNK_CHARS)
    return [f"{title}\n\n{part}" for part in parts] or [title]


def split_text(text: str, limit: int) -> list[str]:
    """Whole paragraphs together, up to about `limit` characters."""
    parts: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        # A paragraph can be longer than a part, for example a log.
        for start in range(0, max(len(paragraph), 1), limit):
            piece = paragraph[start : start + limit]
            if current and len(current) + len(piece) > limit:
                parts.append(current)
                current = ""
            current = f"{current}\n\n{piece}" if current else piece
    parts.append(current)
    return [part.strip() for part in parts if part.strip()]


def _discussion_hash(ticket: JiraTicket) -> str | None:
    comments = [[c.author, c.text] for c in ticket.comments]
    # Only a title is no text to summarize.
    if not ticket.description.strip() and not any(text.strip() for _, text in comments):
        return None
    return _hash(ticket.title, ticket.description, comments)


def _hash(*values: object) -> str:
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _summary_text(ticket: JiraTicket) -> str:
    block_id = new_block_id()
    comments: list[str] = []
    left = _MAX_COMMENTS_CHARS
    is_shortened = ticket.has_more_comments
    # The newest say what counts now.
    for comment in reversed(ticket.comments):
        day = f"{comment.created_at:%Y-%m-%d}" if comment.created_at else "unknown date"
        text = f"{comment.author or 'Unknown'}, {day}:\n{comment.text}"
        if len(text) > left:
            is_shortened = True
            break
        left -= len(text)
        comments.insert(0, text)
    body = [f"{ticket.key} {ticket.title}", ticket.description[:_MAX_DESCRIPTION_CHARS]]
    if comments:
        body.append("Comments, the oldest first:\n\n" + "\n\n".join(comments))
    note = "\n\nSome comments are missing here. Say so in the summary." if is_shortened else ""
    return document_block("\n\n".join(body), block_id) + note + "\n\nWrite the summary now."


def _clock() -> float:
    return time.monotonic()


def _now() -> datetime:
    return datetime.now(timezone.utc)
