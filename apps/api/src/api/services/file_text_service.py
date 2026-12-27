"""The whole text of any file, in parts, for agents that need more than an excerpt
and for people when the browser cannot show the file."""

from __future__ import annotations

import builtins
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from api.services.file_service import EDITABLE_TEXT_MIME_TYPES, FileNotFoundError
from engine.models import File
from engine.repositories import ChunkRepository, FileRepository, StoreFileRepository
from engine.storage import get_file_storage

MAX_PART_CHARS = 24_000


class FileTextUnavailableError(ValueError):
    """The message can be shown to the caller."""


@dataclass
class FileTextPart:
    content: str
    offset: int
    next_offset: int | None
    total_chars: int
    extracted: bool


class FileTextService:
    def __init__(self, session: Session) -> None:
        self._files = FileRepository(session)
        self._store_files = StoreFileRepository(session)
        self._chunks = ChunkRepository(session)
        self._storage = get_file_storage()

    def read(
        self, project_id: UUID, file_id: UUID, *, offset: int = 0, active_only: bool = True
    ) -> FileTextPart:
        file = self._files.get(project_id, file_id, active_only=active_only)
        if file is None:
            raise FileNotFoundError(str(file_id))
        text = self._original(file)
        extracted = text is None
        if text is None:
            text = self.extracted(project_id, file_id)
        if not 0 <= offset < max(len(text), 1):
            raise FileTextUnavailableError(f"offset must be from 0 to {max(len(text) - 1, 0)}")
        end = _part_end(text, offset)
        return FileTextPart(
            content=text[offset:end],
            offset=offset,
            next_offset=end if end < len(text) else None,
            total_chars=len(text),
            extracted=extracted,
        )

    def _original(self, file: File) -> str | None:
        """Only Markdown and text files are readable as they are."""
        if Path(file.filename).suffix.lower() not in EDITABLE_TEXT_MIME_TYPES:
            return None
        try:
            return self._storage.get(file.storage_key).decode("utf-8")
        except (UnicodeDecodeError, builtins.FileNotFoundError):
            return None

    def extracted(self, project_id: UUID, file_id: UUID) -> str:
        """The whole text that was read from the file, without the notes on it."""
        ready = [
            attachment
            for attachment in self._store_files.list_by_file(project_id, file_id)
            if attachment.status == "completed"
        ]
        if not ready:
            raise FileTextUnavailableError(
                "the text of this file is not available. It is still being processed or failed. "
                "See read_document_card for its status."
            )
        # Every attachment has its own copy of the text.
        latest = max(ready, key=lambda attachment: attachment.created_at)
        text = _join(self._chunks.list_contents(latest.id))
        if not text:
            raise FileTextUnavailableError("no readable text was found in this file")
        return text


def _join(chunks: list[str]) -> str:
    """A chunk repeats the titles and column names of the chunk before it at its start.
    `_MATCHES` in the text match repository leaves out the same lines."""
    text = ""
    before: set[str] = set()
    for chunk in chunks:
        lines = chunk.split("\n")
        start = next((n for n, line in enumerate(lines) if line not in before), len(lines))
        before = set(lines)
        rest = "\n".join(lines[start:]).strip("\n")
        if not rest:
            continue
        same_table = rest.startswith("|") and text.rpartition("\n")[2].startswith("|")
        text += ("\n" if same_table else "\n\n") * bool(text) + rest
    return text


def _part_end(text: str, offset: int) -> int:
    """End at a paragraph or line when there is one in the second half of the part."""
    limit = offset + MAX_PART_CHARS
    if limit >= len(text):
        return len(text)
    for separator in ("\n\n", "\n"):
        found = text.rfind(separator, offset + MAX_PART_CHARS // 2, limit)
        if found != -1:
            return found + len(separator)
    return limit
