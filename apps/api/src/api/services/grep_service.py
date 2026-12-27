"""Exact text and pattern search, for questions that ranked search cannot settle:
where something is mentioned, and whether it is mentioned at all."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.engine import Row
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from api.repositories.text_match_repository import TextMatchRepository

MAX_PATTERN_CHARS = 500
MAX_MATCHES = 200
MAX_LINE_CHARS = 300
_MATCH_CHARS = 100
_CHARS_BEFORE_MATCH = 100
# The start of a line often says who wrote it or when, as in chats and logs.
_LINE_START_CHARS = 60
_TIMEOUT_MS = 5000
_INVALID_PATTERN = "2201B"
_CANCELED = "57014"


class GrepPatternError(ValueError):
    """The message can be shown to the caller."""


@dataclass
class GrepPiece:
    chunk_id: UUID
    page_no: int | None
    lines: list[str] = field(default_factory=list)


@dataclass
class GrepFile:
    file_id: UUID
    pieces: list[GrepPiece] = field(default_factory=list)


@dataclass
class GrepResult:
    files: list[GrepFile]
    shown: int
    total_matches: int
    total_files: int
    files_without_text: int


@dataclass
class GrepMatch:
    text: str
    files: int
    matches: int


@dataclass
class GrepMatches:
    matches: list[GrepMatch]
    total: int
    files_without_text: int


class GrepService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._matches = TextMatchRepository(session)

    def grep(
        self,
        *,
        project_id: UUID,
        pattern: str,
        literal: bool = False,
        case_sensitive: bool = False,
        file_id: UUID | None = None,
        filename: str = "",
        limit: int = 50,
    ) -> GrepResult:
        rows = self._run(
            self._matches.find,
            pattern,
            literal,
            project_id=project_id,
            case_sensitive=case_sensitive,
            file_id=file_id,
            filename=filename,
            limit=max(1, min(limit, MAX_MATCHES)),
            before=_CHARS_BEFORE_MATCH,
            width=MAX_LINE_CHARS,
            beginning=_LINE_START_CHARS,
        )

        files: list[GrepFile] = []
        for row in rows:
            if not files or files[-1].file_id != row.file_id:
                files.append(GrepFile(row.file_id))
            pieces = files[-1].pieces
            if not pieces or pieces[-1].chunk_id != row.chunk_id:
                pieces.append(GrepPiece(row.chunk_id, row.page_no))
            pieces[-1].lines.append(_shorten(row.beginning, row.excerpt, row.position, row.length))
        return GrepResult(
            files=files,
            shown=len(rows),
            total_matches=rows[0].total if rows else 0,
            total_files=rows[0].total_files if rows else 0,
            files_without_text=self._matches.count_files_without_text(
                project_id=project_id, file_id=file_id, filename=filename
            ),
        )

    def different_matches(
        self,
        *,
        project_id: UUID,
        pattern: str,
        literal: bool = False,
        case_sensitive: bool = False,
        file_id: UUID | None = None,
        filename: str = "",
        limit: int = 50,
    ) -> GrepMatches:
        """Each different text the pattern matched, the most widespread first."""
        rows = self._run(
            self._matches.find_different,
            pattern,
            literal,
            project_id=project_id,
            case_sensitive=case_sensitive,
            file_id=file_id,
            filename=filename,
            limit=max(1, min(limit, MAX_MATCHES)),
            width=_MATCH_CHARS,
        )
        return GrepMatches(
            matches=[GrepMatch(row.value, row.files, row.matches) for row in rows],
            total=rows[0].total if rows else 0,
            files_without_text=self._matches.count_files_without_text(
                project_id=project_id, file_id=file_id, filename=filename
            ),
        )

    def _run(
        self, find: Callable[..., list[Row]], pattern: str, literal: bool, **options: object
    ) -> list[Row]:
        if not pattern.strip():
            raise GrepPatternError("pattern is empty")
        if len(pattern) > MAX_PATTERN_CHARS:
            raise GrepPatternError(f"pattern is longer than {MAX_PATTERN_CHARS} characters")
        if "\n" in pattern or "\x00" in pattern:
            raise GrepPatternError("pattern must be a single line, because lines are matched")

        self._matches.limit_time(_TIMEOUT_MS)
        try:
            return find(
                pattern=_literal(pattern) if literal else _postgres_pattern(pattern), **options
            )
        except DBAPIError as e:
            self._session.rollback()
            state = getattr(e.orig, "sqlstate", None)
            if state == _INVALID_PATTERN:
                raise GrepPatternError(
                    "pattern is not a valid regular expression. "
                    "Pass literal=true to search for it as plain text."
                ) from e
            if state == _CANCELED:
                raise GrepPatternError("pattern took too long. Use a simpler one.") from e
            raise


def _literal(value: str) -> str:
    return re.sub(r"([^\w\s])", r"\\\1", value)


def _postgres_pattern(pattern: str) -> str:
    """PostgreSQL writes a word boundary as `\\y`. There `\\b` is a backspace."""
    # Without this, a leading `***` changes how PostgreSQL reads the whole pattern.
    if pattern.startswith("***"):
        raise GrepPatternError(
            "pattern is not a valid regular expression. "
            "Pass literal=true to search for it as plain text."
        )
    boundaries = {"b": r"\y", "B": r"\Y"}
    return re.sub(r"\\(.)", lambda m: boundaries.get(m[1], m[0]), pattern)


def _shorten(beginning: str, excerpt: str, position: int, length: int) -> str:
    skipped = max(position - _CHARS_BEFORE_MATCH, 1) - 1
    if skipped <= len(beginning):
        excerpt = beginning[:skipped] + excerpt
        skipped = 0
    before = f"{beginning.strip()} … " if skipped else ""
    after = "…" if skipped + len(excerpt) < length else ""
    return f"{before}{excerpt.strip()}{after}"
