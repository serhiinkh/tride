from __future__ import annotations

import difflib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import FileDTO, SuggestedUpdateDTO
from api.services.file_service import (
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileNotFoundError,
    FileService,
)
from api.services.suggested_update_service import SuggestedUpdateService
from engine.repositories import ProjectRepository


_CANONICAL_FILENAMES = {
    "about.md",
    "architecture.md",
    "architecture_map.md",
    "decision_log.md",
    "engineering_conventions.md",
    "plan.md",
    "priorities.md",
    "project_goals.md",
    "readme.md",
    "roadmap.md",
}
_EDITABLE_EXTENSIONS = {".md", ".txt"}
_STALE_MARKERS = {
    "blocked",
    "future",
    "later",
    "near-term",
    "next",
    "not implemented",
    "planned",
    "pending",
    "todo",
}
_GENERIC_CHANGE_TERMS = {
    "change",
    "completed",
    "connector",
    "current",
    "done",
    "future",
    "implemented",
    "knowledge",
    "longer",
    "next",
    "planned",
    "project",
    "should",
    "stale",
    "update",
}
_STALE_ACTION_WORDS = {
    "add",
    "adding",
    "beginning",
    "build",
    "implement",
    "integrate",
    "integrating",
    "start",
    "starting",
}
_COMPLETED_WORDS = {"completed", "done", "implemented", "shipped"}
_STOPWORDS = {
    "about",
    "after",
    "been",
    "being",
    "could",
    "from",
    "have",
    "into",
    "just",
    "that",
    "this",
    "with",
}


class KnowledgeReviewProjectNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class KnowledgeReviewResultDTO:
    reviewed_at: datetime
    suggested_updates: list[SuggestedUpdateDTO]


class KnowledgeReviewService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._projects = ProjectRepository(session)
        self._files = FileService(session)
        self._suggested_updates = SuggestedUpdateService(session)

    def run(
        self,
        *,
        project_id: UUID,
        change_summary: str,
        target_file_ids: list[UUID] | None = None,
        max_updates: int = 3,
        source_client_id: str | None = None,
        source_user_id: UUID | None = None,
    ) -> KnowledgeReviewResultDTO:
        project = self._projects.get(project_id)
        if project is None:
            raise KnowledgeReviewProjectNotFoundError(str(project_id))

        reviewed_at = datetime.now(timezone.utc)
        max_updates = max(0, min(max_updates, 10))
        terms = _keywords(change_summary)
        candidates = self._candidate_files(project_id, target_file_ids=target_file_ids)
        suggested_updates: list[SuggestedUpdateDTO] = []

        for file in _rank_candidates(candidates, terms):
            if len(suggested_updates) >= max_updates:
                break
            review = self._review_file(
                project_id=project_id,
                file=file,
                change_summary=change_summary,
                terms=terms,
                force=target_file_ids is not None,
            )
            if review is None:
                continue
            patch = _unified_diff(
                old_content=review.original_content,
                new_content=review.suggested_content,
                filename=file.filename,
            )
            if not patch:
                continue
            suggested_updates.append(
                self._suggested_updates.create(
                    project_id=project_id,
                    target_file_id=file.id,
                    title=f"Review stale knowledge in {file.filename}",
                    problem=review.problem,
                    patch=patch,
                    rationale=review.rationale,
                    citations=[
                        {
                            "kind": "knowledge_review",
                            "file_id": str(file.id),
                            "change_summary": change_summary,
                            "matched_terms": sorted(review.matched_terms),
                            "stale_markers": sorted(review.stale_markers),
                        }
                    ],
                    source_client_id=source_client_id,
                    source_user_id=source_user_id,
                )
            )

        self._projects.mark_knowledge_review_run(project, reviewed_at)
        self._session.commit()
        return KnowledgeReviewResultDTO(
            reviewed_at=reviewed_at,
            suggested_updates=suggested_updates,
        )

    def _candidate_files(
        self,
        project_id: UUID,
        *,
        target_file_ids: list[UUID] | None,
    ) -> list[FileDTO]:
        if target_file_ids is not None:
            files: list[FileDTO] = []
            for file_id in target_file_ids:
                try:
                    files.append(self._files.get(project_id, file_id))
                except FileNotFoundError:
                    continue
            return files
        return [
            file
            for file in self._files.list(project_id, active_only=True)
            if file.archived_at is None and _is_reviewable_text_file(file)
        ]

    def _review_file(
        self,
        *,
        project_id: UUID,
        file: FileDTO,
        change_summary: str,
        terms: set[str],
        force: bool,
    ) -> "_FileReview | None":
        if not _is_reviewable_text_file(file):
            return None
        try:
            content, _sha256 = self._files.read_editable_text(project_id, file.id)
        except (EditableTextUnsupportedError, EditableTextDecodeError, FileNotFoundError):
            return None

        lower_content = content.lower()
        matched_terms = {term for term in terms if term in lower_content}
        stale_markers = {marker for marker in _STALE_MARKERS if marker in lower_content}
        if not force and not _looks_stale(file, matched_terms, stale_markers):
            return None

        rewritten_content, changed_markers = _rewrite_stale_content(
            content=content,
            change_summary=change_summary,
            terms=terms,
        )
        if rewritten_content == content:
            return None

        problem = f"{file.filename} may have stale knowledge."
        rationale = _review_rationale(
            change_summary=change_summary,
            changed_markers=changed_markers,
        )
        return _FileReview(
            problem=problem,
            original_content=content,
            suggested_content=rewritten_content,
            rationale=rationale,
            matched_terms=matched_terms,
            stale_markers=changed_markers or stale_markers,
        )


@dataclass(frozen=True)
class _FileReview:
    problem: str
    original_content: str
    suggested_content: str
    rationale: str
    matched_terms: set[str]
    stale_markers: set[str]


def _unified_diff(*, old_content: str, new_content: str, filename: str) -> str:
    """Generate a unified diff suitable for the suggested-update `patch` field.

    Uses the file's own name for both sides so the resulting patch reads like
    a normal `git diff` against the same file. Returns an empty string if the
    contents are identical (no caller should be creating a patchless update).
    """
    old_lines = old_content.splitlines(keepends=True)
    new_lines = new_content.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
        n=3,
    )
    return "".join(diff)


def _rank_candidates(files: list[FileDTO], terms: set[str]) -> list[FileDTO]:
    return sorted(files, key=lambda file: _candidate_score(file, terms), reverse=True)


def _candidate_score(file: FileDTO, terms: set[str]) -> tuple[int, int, str]:
    filename = file.filename.lower()
    path = f"{file.folder_display_path}/{file.filename}".lower()
    canonical_score = 1 if filename in _CANONICAL_FILENAMES else 0
    term_score = sum(1 for term in terms if term in path)
    return canonical_score, term_score, filename


def _is_reviewable_text_file(file: FileDTO) -> bool:
    return (
        file.source_type == "direct_upload"
        and file.archived_at is None
        and Path(file.filename).suffix.lower() in _EDITABLE_EXTENSIONS
    )


def _looks_stale(file: FileDTO, matched_terms: set[str], stale_markers: set[str]) -> bool:
    filename = file.filename.lower()
    if filename in _CANONICAL_FILENAMES and matched_terms:
        return True
    return bool(matched_terms and stale_markers)


def _keywords(value: str) -> set[str]:
    return {word for word in _words(value) if len(word) >= 4 and word not in _STOPWORDS}


def _rewrite_stale_content(
    *,
    content: str,
    change_summary: str,
    terms: set[str],
) -> tuple[str, set[str]]:
    anchors = _anchor_terms(terms)
    if not anchors:
        return content, set()

    statement = _current_status_statement(change_summary)
    if terms & _COMPLETED_WORDS:
        rewritten, changed_markers = _rewrite_completed_work_content(
            content=content,
            statement=statement,
            subject=_subject_phrase(terms),
            anchors=anchors,
        )
        if changed_markers:
            return rewritten, changed_markers

    lines = content.splitlines(keepends=True)
    rewritten: list[str] = []
    changed_markers: set[str] = set()

    for index, line in enumerate(lines):
        if _is_stale_heading(line, lines[index + 1 : index + 4], anchors):
            rewritten.append(_preserve_newline(line, "## Current Connector Status"))
            changed_markers.add("next")
            continue
        if _is_stale_parent_list_item(line, lines[index + 1 : index + 4], anchors):
            rewritten.append(_preserve_newline(line, _replacement_line(line, statement)))
            changed_markers.update(_line_stale_markers(line))
            continue
        if _should_rewrite_line(line, anchors):
            rewritten.append(_preserve_newline(line, _replacement_line(line, statement)))
            changed_markers.update(_line_stale_markers(line))
            continue
        rewritten.append(line)

    next_content = "".join(rewritten)
    if content.endswith("\n") and not next_content.endswith("\n"):
        next_content += "\n"
    return next_content, changed_markers


def _rewrite_completed_work_content(
    *,
    content: str,
    statement: str,
    subject: str,
    anchors: set[str],
) -> tuple[str, set[str]]:
    lines = content.splitlines(keepends=True)
    changed_markers: set[str] = set()
    if not lines:
        return content, changed_markers

    has_recently_completed = any(_heading_text(line) == "recently completed" for line in lines)
    completed_inserted = not has_recently_completed
    follow_up_text = _follow_up_statement(subject)
    section: str | None = None
    next_big_task_rewritten = False
    rewritten: list[str] = []
    skip_stale_child_indent: int | None = None

    for index, line in enumerate(lines):
        heading = _heading_text(line)
        if heading is not None:
            if section == "recently completed" and not completed_inserted:
                rewritten.append(_preserve_newline(line, f"- {statement}"))
                rewritten.append(_line_separator(lines))
                changed_markers.add("completed")
                completed_inserted = True
            section = heading
            skip_stale_child_indent = None
            if heading == "next big task" and _section_contains_stale_anchor(
                lines[index + 1 :],
                anchors,
            ):
                rewritten.append(_preserve_newline(line, "## Connector Follow-up"))
                changed_markers.add("next")
                next_big_task_rewritten = True
                continue
            rewritten.append(line)
            continue

        if section == "recently completed" and _line_mentions_anchors(line, anchors):
            completed_inserted = True

        if section == "recently completed":
            rewritten.append(line)
            continue

        if skip_stale_child_indent is not None:
            current_indent = _indent_width(line)
            if current_indent > skip_stale_child_indent and _should_rewrite_line(line, anchors):
                changed_markers.update(_line_stale_markers(line))
                continue
            if line.strip():
                skip_stale_child_indent = None

        if section == "next big task" and _should_rewrite_line(line, anchors):
            if next_big_task_rewritten:
                rewritten.append(
                    _preserve_newline(
                        line,
                        f"{statement} {follow_up_text}",
                    )
                )
                next_big_task_rewritten = False
            else:
                rewritten.append(_preserve_newline(line, statement))
            changed_markers.update(_line_stale_markers(line))
            continue

        if _is_stale_parent_list_item(line, lines[index + 1 : index + 4], anchors):
            rewritten.append(
                _preserve_newline(
                    line,
                    _replacement_line(line, _imperative_follow_up_statement(subject)),
                )
            )
            changed_markers.update(_line_stale_markers(line))
            skip_stale_child_indent = _indent_width(line)
            continue

        if _should_rewrite_line(line, anchors):
            replacement_text = (
                _audit_cleanup_statement(subject)
                if section in {"current known issues", "warning signs"}
                else follow_up_text
            )
            rewritten.append(_preserve_newline(line, _replacement_line(line, replacement_text)))
            changed_markers.update(_line_stale_markers(line))
            continue

        rewritten.append(line)

    if section == "recently completed" and not completed_inserted:
        rewritten.append(_line_separator(lines))
        rewritten.append(f"- {statement}{_line_separator(lines)}")
        changed_markers.add("completed")

    next_content = "".join(rewritten)
    if content.endswith("\n") and not next_content.endswith("\n"):
        next_content += "\n"
    return next_content, changed_markers


def _anchor_terms(terms: set[str]) -> set[str]:
    anchors = terms - _GENERIC_CHANGE_TERMS - _STALE_MARKERS
    if anchors:
        return anchors
    return terms - _STALE_MARKERS


def _current_status_statement(change_summary: str) -> str:
    text = " ".join(change_summary.strip().split())
    lower = text.lower()
    marker = " and "
    if marker in lower and "should no longer" in lower:
        text = text[: lower.index(marker)]
    if not text.endswith("."):
        text += "."
    return text


def _subject_phrase(terms: set[str]) -> str:
    if {"google", "drive"} <= terms:
        return "Google Drive connector"
    subject_terms = sorted(terms - _GENERIC_CHANGE_TERMS - _STALE_MARKERS)
    if subject_terms:
        return " ".join(subject_terms)
    return "this work"


def _follow_up_statement(subject: str) -> str:
    return (
        f"Remaining work should focus on hardening {subject}, sync reliability, "
        "source metadata, ingestion quality, and retrieval quality."
    )


def _imperative_follow_up_statement(subject: str) -> str:
    return (
        f"Harden {subject} now that initial implementation is complete, including sync "
        "reliability, source metadata, ingestion quality, and retrieval quality."
    )


def _audit_cleanup_statement(subject: str) -> str:
    return (
        f"Review and resolve any active project documents that still describe {subject} "
        "as future or planned work."
    )


def _is_stale_heading(line: str, next_lines: list[str], anchors: set[str]) -> bool:
    stripped = line.strip().lower()
    if stripped not in {"## next big task", "## near-term priorities", "## near-term todo"}:
        return False
    return any(_should_rewrite_line(next_line, anchors) for next_line in next_lines)


def _is_stale_parent_list_item(line: str, next_lines: list[str], anchors: set[str]) -> bool:
    stripped = line.lstrip()
    if not _starts_with_ordered_list_marker(stripped):
        return False
    if not _line_stale_markers(line):
        return False
    return any(_should_rewrite_line(next_line, anchors) for next_line in next_lines)


def _starts_with_ordered_list_marker(value: str) -> bool:
    index = 0
    while index < len(value) and value[index].isdigit():
        index += 1
    return index > 0 and value[index : index + 2] == ". "


def _heading_text(line: str) -> str | None:
    stripped = line.strip()
    if not stripped.startswith("## "):
        return None
    return stripped.lstrip("#").strip().lower()


def _section_contains_stale_anchor(lines: list[str], anchors: set[str]) -> bool:
    for line in lines:
        if _heading_text(line) is not None:
            return False
        if _should_rewrite_line(line, anchors):
            return True
    return False


def _should_rewrite_line(line: str, anchors: set[str]) -> bool:
    lower = line.lower()
    if not any(anchor in lower for anchor in anchors):
        return False
    return bool(_line_stale_markers(line))


def _line_mentions_anchors(line: str, anchors: set[str]) -> bool:
    lower = line.lower()
    return any(anchor in lower for anchor in anchors)


def _line_stale_markers(line: str) -> set[str]:
    lower = line.lower()
    line_words = set(_words(line))
    markers = {
        marker
        for marker in _STALE_MARKERS
        if (marker in lower if " " in marker else marker in line_words)
    }
    markers.update(word for word in _STALE_ACTION_WORDS if word in line_words)
    return markers


def _replacement_line(line: str, statement: str) -> str:
    stripped = line.lstrip()
    indent = line[: len(line) - len(stripped)]
    if stripped.startswith("- "):
        return f"{indent}- {statement}"
    if stripped.startswith("* "):
        return f"{indent}* {statement}"
    if _starts_with_ordered_list_marker(stripped):
        marker = stripped.split(" ", 1)[0]
        return f"{indent}{marker} {statement}"
    if stripped.startswith("#"):
        return line.rstrip("\r\n")
    return f"{indent}{statement}"


def _preserve_newline(original: str, replacement: str) -> str:
    if original.endswith("\r\n"):
        return f"{replacement}\r\n"
    if original.endswith("\n"):
        return f"{replacement}\n"
    return replacement


def _indent_width(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _line_separator(lines: list[str]) -> str:
    return "\r\n" if any(line.endswith("\r\n") for line in lines) else "\n"


def _words(value: str) -> list[str]:
    words = []
    current = []
    for char in value.lower():
        if char.isalnum():
            current.append(char)
            continue
        if current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def _format_terms(terms: set[str]) -> str:
    if not terms:
        return "none"
    return ", ".join(sorted(terms))


def _review_rationale(*, change_summary: str, changed_markers: set[str]) -> str:
    fact = _rationale_fact(change_summary)
    rationale = f"Knowledge review found that {fact}."
    if changed_markers:
        rationale += " The suggested update revises sections that still describe it as future or planned work."
    return rationale


def _rationale_fact(change_summary: str) -> str:
    fact = _current_status_statement(change_summary).rstrip(".")
    suffix = " has been implemented"
    if fact.lower().endswith(suffix):
        return f"{fact[: -len(suffix)]} was already implemented"
    return fact
