"""Writes the card of a document and finds the documents and other cards it belongs to.

The card uses only what the summary step already read. Candidates come from the passages with the
closest meaning. A decision model then says for each one if there is a real link, and which kind.
File names written in a text are connected without a model.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import unquote
from uuid import UUID

from sqlalchemy.orm import Session

from engine.cards import CardDraft
from engine.document_dates import format_date
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.graph import get_graph
from engine.models import Card, DocumentMetadata, File, StoreFile
from engine.providers.decisions import Decision, GeminiDecisionProvider, get_decision_provider
from engine.providers.usage_context import usage_context
from engine.repositories import (
    CardRepository,
    ChunkRepository,
    ConnectedSourceItemRepository,
    DocumentMetadataRepository,
    FileRepository,
    StoreFileRepository,
)
from engine.services.card_service import CardService, Link

log = logging.getLogger(__name__)

SOURCE = "file"
# In a test with made-up tickets, 0.5 let a few wrong links in and 0.8 none.
MIN_PROBABILITY = 0.8
_CANDIDATES = 8
_CONNECTED_BEFORE = 8
_PASSAGES_COMPARED = 20
_PASSAGE_CHARS = 1200
_SUMMARY_CHARS = 1000
_EXACT_WORDS = 60
_OWN_PASSAGES = 8

# {new} is the document with the later date.
_KINDS = {
    "decides": "{new} contains the decision or the reason for what {old} describes.",
    "carries_out": "{new} does what was decided or asked for in {old}.",
    "replaces": "{new} takes the place of {old} or of the solution in it.",
    "makes_outdated": "Because of {new}, a statement in {old} is no longer true.",
    "caused_by": "{old} describes the cause of the problem or work in {new}.",
    "same_subject": "Both are about the same specific problem, plan or case.",
}
_LINK = (
    "Is there a real link between {new} and {old}: a decision, its execution, a replacement, an "
    "outdated statement, a cause or the same specific case? Similar words, the same person or "
    "the same general area are not enough. Many candidates have no real link. "
)
_SAME = (
    "Are {new} and {old} about the same specific problem, plan or case? Similar words, the same "
    "person or the same general area are not enough. Many candidates have no real link. "
)
_FILE_NAME = re.compile(
    r"[^\s/\\()\[\]<>\"'`|*:,;#?]+\.(?:md|txt|pdf|docx?|pptx?|xlsx?|csv|html?|json|ya?ml)\b", re.I
)


@dataclass
class _Candidate:
    card: Card
    distance: float = 2.0
    # Pairs of passages: from the document and from the candidate.
    passages: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _Period:
    """When a text applies, as exactly as it is known. "2026" is a whole year."""

    start: datetime
    end: datetime
    text: str

    def is_after(self, other: _Period) -> bool:
        return self.start >= other.end


class DocumentCardService:
    """Only for the worker, whose session has no reader. It may compare documents that different
    people can read: nothing of a candidate gets into the card, and a connection is shown only to
    people who can see both ends."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._cards = CardRepository(session)
        self._chunks = ChunkRepository(session)
        self._files = FileRepository(session)
        self._items = ConnectedSourceItemRepository(session)
        self._metadata = DocumentMetadataRepository(session)
        self._store_files = StoreFileRepository(session)

    def connect(self, file_id: UUID) -> None:
        """Safe to repeat. The card is saved first, so it is there even when the model fails."""
        if get_graph() is None:
            return
        file = self._files.get_by_id(file_id)
        attachment = self._summarized(file) if file is not None else None
        if file is None or attachment is None:
            log.info("connect_document_job: file %s has no summary, skip", file_id)
            return
        metadata = self._metadata.get_by_file_id(file.project_id, file.id)
        names = _file_names(self._chunks.list_contents(attachment.id)) - {file.filename.lower()}
        period = self._period(file.id, metadata)
        cards = CardService(self._session)
        card_id = cards.save(file.project_id, _draft(file, attachment, metadata, names, period))
        self._session.commit()

        card = self._cards.get(file.project_id, card_id)
        if card is None:
            return
        links, asked = self._mentions(card, names), set()
        decider = get_decision_provider()
        if decider is not None and (candidates := self._candidates(card, attachment.id)):
            asked = {candidate.card.id for candidate in candidates}
            links += self._ask(decider, card, period, candidates)
        cards.replace_document_links(card_id, links, asked=asked)
        self._session.commit()
        log.info("connect_document_job: file %s has %d connections", file_id, len(links))

    def _summarized(self, file: File) -> StoreFile | None:
        found = [
            attachment
            for attachment in self._store_files.list_by_file(file.project_id, file.id)
            if attachment.status == "completed" and attachment.summary
        ]
        return max(found, key=lambda attachment: attachment.created_at, default=None)

    # --- Without a model ---

    def _mentions(self, card: Card, names: set[str]) -> list[Link]:
        """File names in the text, and this file's name in the texts of others. A name that
        several files have, such as README.md, says nothing."""
        own_name = card.title.lower()
        by_name: dict[str, list[Card]] = {}
        for other in self._cards.documents_named(card.project_id, {*names, own_name}):
            by_name.setdefault(other.title.lower(), []).append(other)
        links = [
            Link(card.id, found[0].id, "mentions", "source")
            for name, found in by_name.items()
            if name != own_name and len(found) == 1
        ]
        same_name = [c.id for c in by_name.get(own_name, []) if c.id != card.id]
        CardService(self._session).forget_mentions_of(same_name)
        if not same_name:
            links += [
                Link(other.id, card.id, "mentions", "source")
                for other in self._cards.documents_with_word(card.project_id, own_name)
                if other.id != card.id
            ]
        return links

    # --- With the decision model ---

    def _candidates(self, card: Card, store_file_id: UUID) -> list[_Candidate]:
        passages = [
            chunk
            for chunk in self._chunks.list_by_store_file(store_file_id, limit=2000)
            if chunk.embedding is not None
        ]
        # Spread over the whole document. A long one has hundreds.
        step = max(1, -(-len(passages) // _PASSAGES_COMPARED))
        near: dict[UUID, list[tuple[float, str, str]]] = {}
        assert card.file_id is not None
        for passage in passages[::step]:
            for other_file, content, distance in self._chunks.nearest_in_other_files(
                card.project_id, card.file_id, passage.embedding, limit=10
            ):
                near.setdefault(other_file, []).append((distance, passage.content, content))
        found: dict[UUID, _Candidate] = {}
        for other in self._cards.list_by_files(card.project_id, near):
            assert other.file_id is not None
            pairs = sorted(near[other.file_id])
            found[other.id] = _Candidate(other, pairs[0][0], [(a, b) for _, a, b in pairs[:2]])
        nearest = sorted(found.values(), key=lambda candidate: candidate.distance)[:_CANDIDATES]
        # A changed text can end a connection, so ask about the earlier ones again.
        chosen = {candidate.card.id for candidate in nearest}
        before = {
            row.from_card_id if row.to_card_id == card.id else row.to_card_id
            for row in self._cards.connections_of(card.id)
            if row.found_by == "model"
        } - chosen
        others = self._cards.list_by_ids(card.project_id, sorted(before)[:_CONNECTED_BEFORE])
        return nearest + [found.get(other.id) or _Candidate(other) for other in others]

    def _ask(
        self,
        decider: GeminiDecisionProvider,
        card: Card,
        period: _Period | None,
        candidates: list[_Candidate],
    ) -> list[Link]:
        periods = self._periods(candidates)
        block = new_block_id()
        own_passages = list(dict.fromkeys(own for c in candidates for own, _ in c.passages))
        texts = [
            f"THE DOCUMENT\n{document_block(_describe(card, period, own_passages[:_OWN_PASSAGES]), block)}"
        ]
        questions: dict[str, dict[str, Any]] = {}
        pairs: dict[str, tuple[UUID, UUID]] = {}
        for number, candidate in enumerate(candidates, start=1):
            name, other = f"CANDIDATE {number}", periods.get(candidate.card.id)
            passages = [theirs for _, theirs in candidate.passages]
            texts.append(
                f"{name}\n{document_block(_describe(candidate.card, other, passages), block)}"
            )
            new, old = "THE DOCUMENT", name
            pair = (card.id, candidate.card.id)
            ordered = False
            if period is not None and other is not None:
                ordered = period.is_after(other) or other.is_after(period)
                if other.is_after(period):
                    new, old, pair = old, new, (pair[1], pair[0])
            key = f"c{number}"
            pairs[key] = pair
            # Without an order nobody can say which of the two is outdated.
            rule = _LINK if ordered else _SAME
            questions[f"{key}_link"] = {
                "type": "noul",
                "instructions": rule.format(new=new, old=old) + DOCUMENT_RULE,
            }
            if ordered:
                questions[f"{key}_kind"] = {
                    "type": "choice",
                    "instructions": f"If {new} and {old} are linked, how? {new} is newer.",
                    "criteria": {k: v.format(new=new, old=old) for k, v in _KINDS.items()},
                }
        # Do not keep a database connection during the request.
        project_id = card.project_id
        self._session.commit()
        with usage_context(project_id, "document.connect"):
            answers = decider.decide("\n\n".join(texts), questions)
        return [
            Link(*pair, _kind(answers.get(f"{key}_kind")), "model")
            for key, pair in pairs.items()
            if (answer := answers.get(f"{key}_link")) and answer.p("yes") >= MIN_PROBABILITY
        ]

    def _periods(self, candidates: list[_Candidate]) -> dict[UUID, _Period | None]:
        by_file = {c.card.file_id: c.card for c in candidates if c.card.file_id is not None}
        metadata = {
            row.file_id: row
            for row in self._metadata.list_by_file_ids(candidates[0].card.project_id, list(by_file))
        }
        return {
            c.card.id: _day(c.card.happened_at)
            if c.card.file_id is None
            else self._period(c.card.file_id, metadata.get(c.card.file_id))
            for c in candidates
        }

    def _period(self, file_id: UUID, metadata: DocumentMetadata | None) -> _Period | None:
        """Never the day of the upload, which would make an old document look new."""
        if metadata is not None:
            for value, precision in (
                (metadata.event_at, metadata.event_precision),
                (metadata.effective_at, metadata.effective_precision),
            ):
                if value is not None:
                    return _day(value, precision)
        item = self._items.get_by_file_id(file_id)
        return _day(item.external_modified_at) if item is not None else None


def _kind(answer: Decision | None) -> str:
    return "same_subject" if answer is None else answer.choice


def _day(value: datetime | None, precision: str | None = "day") -> _Period | None:
    if value is None:
        return None
    if precision == "year":
        end = value.replace(year=value.year + 1)
    elif precision == "month":
        end = (value.replace(day=1) + timedelta(days=32)).replace(day=1)
    else:
        value = value.replace(hour=0, minute=0, second=0, microsecond=0)
        end = value + timedelta(days=1)
    return _Period(value, end, format_date(value, precision or "day") or "")


def _describe(card: Card, period: _Period | None, passages: Iterable[str]) -> str:
    lines = [card.title, f"Date: {period.text if period else 'unknown'}"]
    lines.append(card.summary[:_SUMMARY_CHARS])
    lines += [f"Passage: {text[:_PASSAGE_CHARS]}" for text in passages]
    return "\n\n".join(lines)


def _file_names(texts: Iterable[str]) -> set[str]:
    return {
        unquote(match).rsplit("/", 1)[-1].lower() for t in texts for match in _FILE_NAME.findall(t)
    }


def _draft(
    file: File,
    attachment: StoreFile,
    metadata: DocumentMetadata | None,
    names: set[str],
    period: _Period | None,
) -> CardDraft:
    entities = [str(entity) for entity in (metadata.entities if metadata else [])]
    return CardDraft(
        source=SOURCE,
        external_id=str(file.id),
        kind="document",
        file_id=file.id,
        title=file.filename,
        summary=attachment.summary or "",
        topics=metadata.topics if metadata else [],
        exact_words=list(dict.fromkeys([*sorted(names), *entities]))[:_EXACT_WORDS],
        happened_at=period.start if period else None,
        connections=None,
    )
