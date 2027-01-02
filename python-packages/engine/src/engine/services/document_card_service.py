"""Writes the cards of a document and its sections, and finds what the sections belong to.

The document's card uses only what the summary step already found out. Sections are points of
their own, because a file can hold dozens of decisions. Names in a text, such as "rules.md" or
"D-067", connect without a model. For the rest, search finds sections with a close meaning, and
a decision model says for each one if there is a real link, and which kind.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.cards import CardDraft, Named
from engine.document_dates import format_date, parse_date
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.ingestion.sections import Section, has_own_titles, split_chunks, split_markdown
from engine.models import Card, Chunk, DocumentMetadata, File, StoreFile
from engine.providers.decisions import Decision, DecisionProvider, get_decision_provider
from engine.providers.usage_context import usage_context
from engine.queues import get_queue
from engine.repositories import (
    CardRepository,
    ChunkRepository,
    ConnectedSourceItemRepository,
    DocumentMetadataRepository,
    EmbeddingStateRepository,
    FileRepository,
    StoreFileRepository,
)
from engine.services.card_service import CardService, Link
from engine.storage import get_file_storage

log = logging.getLogger(__name__)

SOURCE = "file"
# In a test with made-up tickets, 0.5 let a few wrong links in and 0.8 none.
MIN_PROBABILITY = 0.8
SECTIONS_PER_JOB = 25
_CANDIDATES = 8
_FROM_SAME_FILE = 3
_CONNECTED_BEFORE = 8
_CHUNKS_COMPARED = 3
_NEAREST_CHUNKS = 15
_OWN_CHARS = 2000
_CANDIDATE_CHARS = 1200

# {new} has the later date.
_IN_ORDER = {
    "decides": "{new} contains the decision or the reason for what {old} describes.",
    "carries_out": "{new} does what was decided or asked for in {old}.",
    "replaces": "{new} takes the place of {old} or of the solution in it.",
    "makes_outdated": "Because of {new}, a statement in {old} is no longer true.",
    "caused_by": "{old} describes the cause of the problem or work in {new}.",
}
_SAME = {"same_subject": "Both are only about the same problem, plan or case."}
# Without an order nobody can say which of the two is outdated.
_ANY_ORDER = ("decides", "carries_out")
_CHANGES = {"replaces", "makes_outdated"}

_LINK = (
    "Is there a real link between {new} and {old}: a decision, its execution, a replacement, an "
    "outdated statement, a cause or the same specific case? Similar words, the same person or "
    "the same general area are not enough. Many candidates have no real link."
)
_CHANGE = (
    "Does {new} say or show that something specific in {old} was changed, decided differently, "
    "or is no longer true?"
)
_NUMBERED = re.compile(r"([A-Z][A-Z0-9]*)-(\d+)\b")
_DATE = re.compile(r"\b(\d{4}-\d\d-\d\d)\b")
_DATE_LINE = re.compile(r"\bdate\W{1,6}(\d{4}-\d\d(?:-\d\d)?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class _Period:
    """When a text applies, as exactly as it is known. "2026" is a whole year."""

    start: datetime
    end: datetime
    precision: str

    @property
    def text(self) -> str:
        return format_date(self.start, self.precision) or ""

    def is_after(self, other: _Period) -> bool:
        return self.start >= other.end


class DocumentCardService:
    """Only for the worker, whose session has no reader. It may compare texts that different
    people can read: nothing of a candidate gets into the card, and a connection is shown only to
    people who can see both ends."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._cards = CardRepository(session)
        self._chunks = ChunkRepository(session)
        self._vectors = EmbeddingStateRepository(session)
        self._files = FileRepository(session)
        self._items = ConnectedSourceItemRepository(session)
        self._metadata = DocumentMetadataRepository(session)
        self._store_files = StoreFileRepository(session)

    def connect(self, file_id: UUID) -> None:
        """Saves the cards and queues the comparison of new and changed sections. Safe to
        repeat."""
        if not get_settings().document_connections:
            return
        file = self._files.get_by_id(file_id)
        attachment = self._summarized(file) if file is not None else None
        if file is None or attachment is None:
            log.info("connect_document_job: file %s has no summary, skip", file_id)
            return
        metadata = self._metadata.get_by_file_id(file.project_id, file.id)
        period = self._period(file.id, metadata)
        drafts = [_document_draft(file, attachment, metadata, period)]
        drafts += [_section_draft(file, s, period) for s in self._sections(file, attachment)]

        cards = CardService(self._session)
        self._cards.lock_connections(file.project_id)
        old = {c.external_id: c for c in self._cards.list_by_files(file.project_id, [file.id])}
        saved: list[UUID] = []
        names: set[str] = set()
        for draft in drafts:
            before = old.pop(draft.external_id, None)
            if before is not None and before.content_hash == draft.content_hash:
                # The chunks are new whenever the file was processed again.
                before.chunk_ids = draft.chunk_ids
                continue
            names |= {*draft.names, *(before.names if before is not None else [])}
            saved.append(cards.save(file.project_id, draft))
        for gone in old.values():
            names |= set(gone.names)
            cards.delete(gone.id)
        self._session.flush()
        cards.link_mentions(file.project_id, saved, names=names)

        if get_decision_provider() is not None:
            waiting = [
                str(card.id)
                for card in self._cards.list_by_files(file.project_id, [file.id])
                if card.kind == "section" and card.compared_hash != card.content_hash
            ]
            for start in range(0, len(waiting), SECTIONS_PER_JOB):
                get_queue().enqueue_with(
                    self._session,
                    "compare_sections_job",
                    {"card_ids": waiting[start : start + SECTIONS_PER_JOB]},
                )
        self._session.commit()
        log.info("connect_document_job: file %s has %d sections", file_id, len(drafts) - 1)

    def compare(self, card_ids: Iterable[UUID]) -> None:
        """Asks the decision model about each section. Those that are done are not asked again."""
        decider = get_decision_provider()
        if not get_settings().document_connections or decider is None:
            return
        for card_id in card_ids:
            card = self._cards.find(card_id)
            if card is None or card.compared_hash == card.content_hash:
                continue
            project_id, content_hash = card.project_id, card.content_hash
            candidates = self._candidates(card)
            asked = {candidate.id for candidate in candidates}
            links = self._ask(decider, card, candidates) if candidates else []
            self._cards.lock_connections(project_id)
            CardService(self._session).replace_model_links(card_id, links, asked=asked)
            self._cards.set_compared(card_id, content_hash)
            self._session.commit()

    def _summarized(self, file: File) -> StoreFile | None:
        found = [
            attachment
            for attachment in self._store_files.list_by_file(file.project_id, file.id)
            if attachment.status == "completed" and attachment.summary
        ]
        return max(found, key=lambda attachment: attachment.created_at, default=None)

    def _sections(self, file: File, attachment: StoreFile) -> list[Section]:
        chunks = self._chunks.list_texts(attachment.id)
        if not has_own_titles(file.filename):
            return split_chunks(file.filename, chunks)
        text = get_file_storage().get(file.storage_key).decode("utf-8", errors="replace")
        return split_markdown(file.filename, text, chunks)

    def _period(self, file_id: UUID, metadata: DocumentMetadata | None) -> _Period | None:
        """Never the day of the upload, which would make an old document look new."""
        if metadata is not None:
            for value, precision in (
                (metadata.event_at, metadata.event_precision),
                (metadata.effective_at, metadata.effective_precision),
            ):
                if value is not None:
                    return _period(value, precision)
        item = self._items.get_by_file_id(file_id)
        return _period(item.external_modified_at) if item is not None else None

    # --- With the decision model ---

    def _candidates(self, card: Card) -> list[Card]:
        distances: dict[str, float] = {}
        files: set[UUID] = set()
        own_chunks = [UUID(chunk_id) for chunk_id in card.chunk_ids[:_CHUNKS_COMPARED]]
        used = self._vectors.active()
        for vector in self._vectors.read(Chunk, used, own_chunks).values():
            for chunk_id, file_id, distance in self._chunks.nearest(
                card.project_id, vector, limit=_NEAREST_CHUNKS, vectors=used
            ):
                files.add(file_id)
                key = str(chunk_id)
                distances[key] = min(distance, distances.get(key, distance))
        found = [
            other
            for other in self._cards.list_by_chunks(
                card.project_id, files, [UUID(key) for key in distances]
            )
            if other.id != card.id
        ]
        # A chunk can hold several sections, so prefer those that share rare words too.
        words = _words(card)
        found.sort(
            key=lambda other: (
                min(distances[key] for key in other.chunk_ids if key in distances)
                - 0.2 * len(words & _words(other)) / (len(words) or 1)
            )
        )
        nearest: list[Card] = []
        same_file = 0
        for other in found:
            if other.file_id == card.file_id:
                # Sections of one file belong together anyway. Only a change says more.
                if not _order(card, other):
                    continue
                same_file += 1
                if same_file > _FROM_SAME_FILE:
                    continue
            nearest.append(other)
            if len(nearest) == _CANDIDATES:
                break
        # A changed text can end a connection, so ask about the earlier ones again.
        before = {
            row.from_card_id if row.to_card_id == card.id else row.to_card_id
            for row in self._cards.connections_of(card.id)
            if row.found_by == "model"
        } - {other.id for other in nearest}
        return nearest + self._cards.list_by_ids(
            card.project_id, sorted(before)[:_CONNECTED_BEFORE]
        )

    def _ask(self, decider: DecisionProvider, card: Card, candidates: list[Card]) -> list[Link]:
        block, own = new_block_id(), "THIS TEXT"
        texts = [DOCUMENT_RULE, f"{own}\n{_describe(card, _OWN_CHARS, block)}"]
        questions: dict[str, dict[str, Any]] = {}
        options: dict[str, dict[str, Link]] = {}
        for number, other in enumerate(candidates, start=1):
            name, key = f"CANDIDATE {number}", f"c{number}"
            texts.append(f"{name}\n{_describe(other, _CANDIDATE_CHARS, block)}")
            sides = [(own, card.id, name, other.id), (name, other.id, own, card.id)]
            order = _order(card, other)
            if order:
                sides = sides[:1] if order > 0 else sides[1:]
            criteria: dict[str, str] = {}
            options[key] = {}
            for side, (new, new_id, old, old_id) in enumerate(sides):
                for kind in _IN_ORDER if order else _ANY_ORDER:
                    option = f"{kind}_{side}"
                    criteria[option] = _IN_ORDER[kind].format(new=new, old=old)
                    if kind in _CHANGES or card.file_id is None or card.file_id != other.file_id:
                        options[key][option] = Link(new_id, old_id, kind, "model")
            criteria |= _SAME
            # Search finds similar documents anyway. For tickets and chats it says more.
            if card.kind != "section" or other.kind != "section":
                new_id, old_id = sides[0][1], sides[0][3]
                options[key]["same_subject"] = Link(new_id, old_id, "same_subject", "model")
            new, old = sides[0][0], sides[0][2]
            questions[f"{key}_link"] = {
                "type": "noul",
                "instructions": _LINK.format(new=new, old=old),
            }
            questions[f"{key}_kind"] = {
                "type": "choice",
                "instructions": f"If {new} and {old} are linked, how?",
                "criteria": criteria,
            }
            if order:
                questions[f"{key}_change"] = {
                    "type": "noul",
                    "instructions": _CHANGE.format(new=new, old=old),
                }
        # Do not keep a database connection during the request.
        project_id = card.project_id
        self._session.commit()
        with usage_context(project_id, "document.connect"):
            answers = decider.decide("\n\n".join(texts), questions)
        links = []
        for key, by_option in options.items():
            kind = answers.get(f"{key}_kind")
            if kind is None or not _yes(answers.get(f"{key}_link")):
                continue
            link = by_option.get(kind.choice)
            changed = _yes(answers.get(f"{key}_change"))
            if link is not None and (changed or link.kind not in _CHANGES):
                links.append(link)
            # A text can carry out a plan and show that a part of it is no longer true.
            if changed and (link is None or link.kind not in _CHANGES):
                links.append(by_option["makes_outdated_0"])
        return links


def _yes(answer: Decision | None) -> bool:
    return answer is not None and answer.p("yes") >= MIN_PROBABILITY


def _period(value: datetime | None, precision: str | None = "day") -> _Period | None:
    if value is None:
        return None
    if precision == "year":
        return _Period(value, value.replace(year=value.year + 1), "year")
    if precision == "month":
        end = (value.replace(day=1) + timedelta(days=32)).replace(day=1)
        return _Period(value, end, "month")
    value = value.replace(hour=0, minute=0, second=0, microsecond=0)
    return _Period(value, value + timedelta(days=1), "day")


def _order(card: Card, other: Card) -> int:
    """1 when `card` is later, -1 when `other` is, 0 when nobody knows."""
    first = _period(card.happened_at, card.date_precision)
    second = _period(other.happened_at, other.date_precision)
    if first is not None and second is not None:
        if first.is_after(second):
            return 1
        if second.is_after(first):
            return -1
    # On the same day, or without a date, D-046 still comes after D-045.
    a, b = _NUMBERED.match(card.title), _NUMBERED.match(other.title)
    if a is None or b is None or a[1] != b[1]:
        return 0
    return (int(a[2]) > int(b[2])) - (int(a[2]) < int(b[2]))


def _own_period(section: Section, document: _Period | None) -> _Period | None:
    """A log has a date for each entry, in its title or written as "Date: 2026-03-15"."""
    match = _DATE_LINE.search(section.text[:400]) or _DATE.search(section.title)
    if match:
        value, precision = parse_date(match[1])
        if value is not None:
            return _period(value, precision)
    return document


def _describe(card: Card, chars: int, block: str) -> str:
    period = _period(card.happened_at, card.date_precision)
    place = card.place["name"] if card.place else card.source
    head = f"{place}: {card.title}\nDate: {period.text if period else 'unknown'}"
    return document_block(f"{head}\n\n{card.summary[:chars]}", block)


def _words(card: Card) -> set[str]:
    return {word for word in re.findall(r"[\w-]{5,}", f"{card.title} {card.summary}".lower())}


def _hash(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()


def _document_draft(
    file: File, attachment: StoreFile, metadata: DocumentMetadata | None, period: _Period | None
) -> CardDraft:
    summary = attachment.summary or ""
    topics = metadata.topics if metadata else []
    entities = [str(entity) for entity in metadata.entities] if metadata else []
    return CardDraft(
        source=SOURCE,
        external_id=str(file.id),
        kind="document",
        file_id=file.id,
        title=file.filename,
        summary=summary,
        topics=topics,
        exact_words=entities,
        names=[file.filename.lower()],
        content_hash=_hash(file.filename, summary, topics, entities, period),
        **_dates(period),
    )


def _section_draft(file: File, section: Section, document: _Period | None) -> CardDraft:
    period = _own_period(section, document)
    return CardDraft(
        source=SOURCE,
        external_id=f"{file.id}#{_hash(section.key)[:20]}",
        kind="section",
        file_id=file.id,
        title=section.title,
        summary=section.text,
        place=Named(key=str(file.id), name=file.filename),
        names=list(section.names),
        mentions=list(section.mentions),
        chunk_ids=[str(chunk_id) for chunk_id in section.chunk_ids],
        content_hash=_hash(file.filename, section.key, section.text, period),
        **_dates(period),
    )


def _dates(period: _Period | None) -> dict[str, Any]:
    if period is None:
        return {}
    return {"happened_at": period.start, "date_precision": period.precision}
