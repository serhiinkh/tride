"""Project brief for the empty chat: a title, a short overview and suggested questions.

Built from the per-file summaries and labels the summarization stage already
stores, so it costs one LLM call per change to the set of ready files. The
result is stored in `project_briefs` with a fingerprint of its inputs and is
reused until that fingerprint changes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import FileDTO
from api.repositories import ProjectBriefRepository
from api.services.file_service import FileService
from api.services.project_snapshot_service import _best_attachment
from engine.document_text import DOCUMENT_RULE, document_block, new_block_id
from engine.providers import get_llm_provider
from engine.providers.base import LLMProvider
from engine.providers.usage_context import usage_context

log = logging.getLogger(__name__)

# Bounds on what goes into the prompt. Large projects send the most recent
# files only; the label counts still cover every file.
MAX_PROMPT_FILES = 60
MAX_SUMMARY_CHARS = 400
QUESTION_COUNT = 3
MAX_TITLE_CHARS = 60
MAX_OVERVIEW_CHARS = 600
MAX_QUESTION_CHARS = 160
MAX_LABELS = 6

BriefStatus = Literal["empty", "pending", "ready", "unavailable"]

_SYSTEM_PROMPT = (
    "You orient a new teammate in a project knowledge base. You receive a list "
    "of documents, each with a filename, a category label and a short summary. "
    "Return one JSON object with three keys.\n\n"
    "title: 3 to 6 words naming what these documents are about, like a heading. "
    "Use concrete subjects from the summaries. Sentence case, no final period, and "
    "no filler such as overview, documents or knowledge base.\n\n"
    "overview: 2 or 3 plain sentences saying what this project is about and "
    "what kinds of material it holds. Name concrete subjects from the "
    "summaries. Do not describe the list itself or count files.\n\n"
    f"questions: exactly {QUESTION_COUNT} questions a newcomer would ask that "
    "these documents can clearly answer. Each must be specific to facts in the "
    "summaries, under 15 words, and end with a question mark. Cover different "
    "documents or topics. Never ask about something the summaries do not "
    "mention.\n\n"
    "Write short, direct sentences. Do not use semicolons or long dashes. "
    f"Return only the JSON object.\n\n{DOCUMENT_RULE}"
)


@dataclass(frozen=True)
class LabelCountDTO:
    label: str
    count: int


@dataclass(frozen=True)
class ProjectBriefDTO:
    status: BriefStatus
    file_count: int
    ready_file_count: int
    labels: list[LabelCountDTO] = field(default_factory=list)
    title: str | None = None
    overview: str | None = None
    questions: list[str] = field(default_factory=list)
    generated_at: datetime | None = None
    stale: bool = False


@dataclass(frozen=True)
class _ReadyFile:
    file_id: UUID
    filename: str
    label: str | None
    summary: str
    created_at: datetime


class ProjectBriefService:
    def __init__(self, session: Session, llm: LLMProvider | None = None) -> None:
        self._session = session
        self._files = FileService(session)
        self._briefs = ProjectBriefRepository(session)
        self._llm = llm

    def get(self, project_id: UUID) -> ProjectBriefDTO:
        files = [f for f in self._files.list(project_id, active_only=True) if f.archived_at is None]
        # Everyone in the project reads the same introduction, so it uses only files that
        # everyone can read.
        uploaded = [f for f in files if f.source_type == "direct_upload"]
        ready = _ready_files(uploaded)
        base = {
            "file_count": len(files),
            "ready_file_count": len(ready),
            "labels": _label_counts(files),
        }
        if not files:
            return ProjectBriefDTO(status="empty", **base)
        if not uploaded:
            return ProjectBriefDTO(status="unavailable", **base)
        if not ready:
            return ProjectBriefDTO(status="pending", **base)

        fingerprint = _fingerprint(ready)
        stored = self._briefs.get(project_id)
        if stored is not None and stored.fingerprint == fingerprint:
            return ProjectBriefDTO(
                status="ready",
                title=stored.title,
                overview=stored.overview,
                questions=list(stored.questions),
                generated_at=stored.generated_at,
                **base,
            )

        try:
            with usage_context(project_id, "project.brief"):
                title, overview, questions = self._generate(ready)
        except Exception:
            log.warning("project brief generation failed for %s", project_id, exc_info=True)
            if stored is not None:
                return ProjectBriefDTO(
                    status="ready",
                    title=stored.title,
                    overview=stored.overview,
                    questions=list(stored.questions),
                    generated_at=stored.generated_at,
                    stale=True,
                    **base,
                )
            return ProjectBriefDTO(status="unavailable", **base)

        self._briefs.upsert(
            project_id,
            fingerprint=fingerprint,
            title=title,
            overview=overview,
            questions=questions,
        )
        self._session.commit()
        refreshed = self._briefs.get(project_id)
        return ProjectBriefDTO(
            status="ready",
            title=title,
            overview=overview,
            questions=questions,
            generated_at=refreshed.generated_at if refreshed else None,
            **base,
        )

    def _generate(self, ready: list[_ReadyFile]) -> tuple[str | None, str, list[str]]:
        llm = self._llm or get_llm_provider()
        raw = llm.generate(_SYSTEM_PROMPT, _build_prompt(ready))
        return _parse_response(raw)


def _ready_files(files: list[FileDTO]) -> list[_ReadyFile]:
    ready: list[_ReadyFile] = []
    for f in files:
        attachment = _best_attachment(f.attachments)
        if attachment is None or attachment.status != "completed" or not attachment.summary:
            continue
        ready.append(
            _ReadyFile(
                file_id=f.id,
                filename=f.filename,
                label=attachment.label,
                summary=attachment.summary,
                created_at=f.created_at,
            )
        )
    return ready


def _label_counts(files: list[FileDTO]) -> list[LabelCountDTO]:
    counts: Counter[str] = Counter()
    for f in files:
        attachment = _best_attachment(f.attachments)
        if attachment is not None and attachment.label:
            counts[attachment.label] += 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].lower()))
    return [LabelCountDTO(label=label, count=count) for label, count in ordered[:MAX_LABELS]]


def _fingerprint(ready: list[_ReadyFile]) -> str:
    """Stable hash of the brief's inputs: which files are ready and what their
    summaries say. Order-independent so listing order never forces a rebuild."""
    parts = sorted(
        f"{item.file_id}:{item.label or ''}:{hashlib.sha256(item.summary.encode()).hexdigest()}"
        for item in ready
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _build_prompt(ready: list[_ReadyFile]) -> str:
    recent = sorted(ready, key=lambda item: item.created_at, reverse=True)[:MAX_PROMPT_FILES]
    lines: list[str] = []
    for item in recent:
        lines.append(f"- {item.filename} [{item.label or 'Unlabeled'}]")
        lines.append(f"  {_compact(item.summary, MAX_SUMMARY_CHARS)}")
    heading = f"Documents ({len(recent)} of {len(ready)}):"
    return f"{heading}\n\n" + document_block("\n".join(lines), new_block_id())


def _parse_response(raw: str) -> tuple[str | None, str, list[str]]:
    if not raw or not raw.strip():
        raise ValueError("model returned empty response")
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match is None:
        raise ValueError(f"no JSON object found in model output: {raw[:120]!r}")
    data: dict[str, Any] = json.loads(match.group(0))

    overview = _clean(str(data.get("overview", "")))
    if not overview:
        raise ValueError("empty overview")
    overview = _compact(overview, MAX_OVERVIEW_CHARS)

    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list):
        raise ValueError("questions is not a list")
    questions: list[str] = []
    for value in raw_questions:
        text = _clean(str(value))
        if text and not text.endswith("?"):
            text = f"{text.rstrip('.')}?"
        if not text or len(text) > MAX_QUESTION_CHARS or text in questions:
            continue
        questions.append(text)
    if not questions:
        raise ValueError("no usable questions")
    return _parse_title(data.get("title")), overview, questions[:QUESTION_COUNT]


def _parse_title(value: Any) -> str | None:
    """The title is optional: without a usable one the app shows the project name.
    A title that is too long is dropped, because a cut-off heading reads badly."""
    if not isinstance(value, str):
        return None
    title = _clean(value).strip("\"'").rstrip(".").strip()
    return title if title and len(title) <= MAX_TITLE_CHARS else None


def _clean(text: str) -> str:
    """Normalize whitespace and apply the UI writing rules (no long dashes or
    semicolons) in case the model ignores the instruction."""
    text = " ".join(text.split())
    text = re.sub(r"\s*[\u2014\u2013]\s*", ", ", text)
    return text.replace(";", ",").strip()


def _compact(value: str, limit: int) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1].rstrip()}..."
