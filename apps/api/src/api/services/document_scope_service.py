from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from engine.repositories import DocumentCandidate, DocumentMetadataRepository


@dataclass(frozen=True)
class DocumentScope:
    candidates: list[DocumentCandidate]
    evidence_query: str
    answer_mode: str

    @property
    def file_ids(self) -> list[UUID]:
        return [candidate.file_id for candidate in self.candidates]


_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


def build_document_scope(
    session: Session,
    *,
    project_id: UUID,
    user_query: str,
) -> DocumentScope | None:
    query = user_query.casefold()
    asks_about_documents = any(
        term in query
        for term in (
            "meeting",
            "standup",
            "document",
            "report",
            "spec",
            "contract",
            "resume",
            "cv",
        )
    )
    temporal = any(term in query for term in ("last", "latest", "recent", "date", "when", "june"))
    if not asks_about_documents or not temporal:
        return None

    document_kinds: list[str] | None = None
    if any(term in query for term in ("meeting", "standup", "daily")):
        document_kinds = ["meeting_notes", "transcript"]

    query_terms = _query_terms(query)
    month_start, month_end = _month_range(query)
    candidates = DocumentMetadataRepository(session).find_candidates(
        project_id=project_id,
        query_terms=query_terms,
        document_kinds=document_kinds,
        event_at_start=month_start,
        event_at_end=month_end,
        order_latest=True,
        limit=100,
    )
    if not candidates:
        return None

    if "date" in query or query.startswith("when "):
        return DocumentScope(
            candidates=candidates,
            evidence_query=user_query,
            answer_mode="document_list",
        )

    if any(term in query for term in ("last", "latest", "recent")):
        return DocumentScope(
            candidates=candidates[:5],
            evidence_query="what was discussed",
            answer_mode="scoped_search",
        )

    return DocumentScope(
        candidates=candidates,
        evidence_query=user_query,
        answer_mode="scoped_search",
    )


def _query_terms(query: str) -> list[str]:
    terms: list[str] = []
    for candidate in ("standup", "daily", "design", "planning", "review", "demo"):
        if candidate in query:
            terms.append(candidate)
    return terms


def _month_range(query: str) -> tuple[datetime | None, datetime | None]:
    year_match = re.search(r"\b(20\d{2})\b", query)
    year = int(year_match.group(1)) if year_match else datetime.now(timezone.utc).year
    for name, month in _MONTHS.items():
        if name not in query:
            continue
        start = datetime(year, month, 1, tzinfo=timezone.utc)
        if month == 12:
            end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
        return start, end
    return None, None
