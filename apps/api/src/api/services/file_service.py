"""File upload + lifecycle, scoped to a project.

Upload combines two operations: persist the File row AND create a fresh
StoreFile attachment in the project's default store, then enqueue ingestion.
This is the only way files enter a project.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from api.dto import ChunkPreviewDTO, FileDTO, StoreFileDTO
from api.repositories import StoreRepository
from engine.config import get_settings
from engine.models import File, StoreFile
from engine.queues import get_queue
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    FolderRepository,
    StoreFileRepository,
)
from engine.storage import get_file_storage


# Allowlist of file extensions we accept for ingestion. Aligned with what
# Docling can actually parse well in the default DocumentConverter pipeline.
# Audio/video, specialized XML (USPTO/JATS/XBRL), METS_GBS archives, and
# Docling's own JSON round-trip format are deliberately excluded — the
# audio pipeline isn't wired and the rest are too niche to surface.
ALLOWED_EXTENSIONS = frozenset({
    # Office documents
    ".pdf", ".docx", ".pptx", ".xlsx",
    # Markup / plain text (Docling treats .txt as Markdown)
    ".md", ".txt", ".html", ".htm", ".adoc", ".tex",
    # Tabular
    ".csv",
    # Images — go through Docling's OCR pipeline
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp",
})

# Human-readable summary used in error messages on both sides of the API.
SUPPORTED_TYPES_SUMMARY = (
    "PDF, Word, PowerPoint, Excel, CSV, Markdown, plain text, HTML, "
    "AsciiDoc, LaTeX, and common image formats"
)


class FileTooLargeError(ValueError):
    """Raised when an uploaded file exceeds `settings.max_file_bytes`."""


class UnsupportedFileTypeError(ValueError):
    """Raised when the file's extension is not on the allowlist. Message
    is user-facing — the API surfaces it verbatim in the 415 response so
    the UI can show the user why their upload was rejected."""

    def __init__(self, extension: str) -> None:
        ext_label = extension or "no extension"
        super().__init__(
            f"File type {ext_label!r} isn't supported. "
            f"Supported types: {SUPPORTED_TYPES_SUMMARY}."
        )
        self.extension = extension


class FileNotFoundError(LookupError):
    """Raised when the file isn't in the requested project."""


class ChunkNotFoundError(LookupError):
    """Raised when a chunk lookup (e.g. citation context) misses — the chunk
    is gone (file deleted, re-ingested) or never belonged to the project."""


class FolderNotFoundError(LookupError):
    """Raised when an upload references a folder that doesn't exist (or
    belongs to a different project)."""


class DefaultStoreMissingError(RuntimeError):
    """Raised if a project has no default store (data inconsistency — should never happen
    because ProjectService.create() always provisions one)."""


class FileService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
        self._store_files = StoreFileRepository(session)
        self._stores = StoreRepository(session)
        self._folders = FolderRepository(session)
        self._storage = get_file_storage()
        self._queue = get_queue()

    def upload(
        self,
        *,
        project_id: UUID,
        filename: str,
        mime_type: str,
        data: bytes,
        attributes: dict | None = None,
        chunking_strategy: dict | None = None,
        store_id: UUID | None = None,
        folder_id: UUID | None = None,
    ) -> FileDTO:
        """Persist file (deduped by sha within project) and attach it to a store
        (always a fresh attachment, even on duplicate upload). Enqueues ingest.

        ``folder_id``: if set, the file is placed inside that folder and its
        denormalized ``folder_path`` is set from the folder's path.
        """
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise UnsupportedFileTypeError(ext)

        max_bytes = get_settings().max_file_bytes
        if len(data) > max_bytes:
            raise FileTooLargeError(f"file exceeds max size of {max_bytes} bytes")

        # resolve target store
        if store_id is not None:
            store = self._stores.find_by_project_and_id(project_id, store_id)
        else:
            store = self._stores.get_default_for_project(project_id)
        if store is None:
            raise DefaultStoreMissingError(str(project_id))

        # resolve target folder for path denormalization
        folder_path = "/"
        if folder_id is not None:
            folder = self._folders.find_by_id(folder_id)
            if folder is None or folder.project_id != project_id:
                raise FolderNotFoundError(str(folder_id))
            folder_path = folder.path

        sha = hashlib.sha256(data).hexdigest()
        existing = self._files.find_by_sha(project_id, sha)
        if existing is not None:
            file_row = existing
        else:
            file_id = uuid4()
            storage_key = f"{project_id}/{file_id}"
            self._storage.put(storage_key, data, mime_type)
            file_row = File(
                id=file_id,
                project_id=project_id,
                folder_id=folder_id,
                folder_path=folder_path,
                filename=filename,
                mime_type=mime_type,
                byte_size=len(data),
                sha256=sha,
                storage_key=storage_key,
            )
            self._files.add(file_row)
            self._session.flush()  # populate file_row.id

        # always create a fresh attachment so re-uploading triggers re-ingestion
        store_file = StoreFile(
            project_id=project_id,
            store_id=store.id,
            file_id=file_row.id,
            attributes=attributes or {},
            chunking_strategy=chunking_strategy or {},
            status="in_progress",
        )
        self._store_files.add(store_file)
        self._session.commit()

        self._queue.enqueue("ingest_job", {"store_file_id": str(store_file.id)})
        return self._to_dto(file_row, [store_file])

    def list(
        self,
        project_id: UUID,
        *,
        folder_id: UUID | None = None,
        root_only: bool = False,
    ) -> list[FileDTO]:
        """List files in the project. Three modes:

        - default (no filter): every file in the project (used by chat
          citations, search, and the file picker)
        - ``folder_id`` set: only files in that folder
        - ``root_only=True``: only files at project root (folder_id IS NULL).
          Mutually exclusive with ``folder_id``.
        """
        all_files = self._files.list_by_project(project_id)
        if folder_id is not None:
            files = [f for f in all_files if f.folder_id == folder_id]
        elif root_only:
            files = [f for f in all_files if f.folder_id is None]
        else:
            files = all_files
        # batch-fetch all attachments for these files
        attachments_by_file: dict[UUID, list[StoreFile]] = {f.id: [] for f in files}
        for f in files:
            for sf in self._store_files.list_by_file(project_id, f.id):
                attachments_by_file[f.id].append(sf)
        return [self._to_dto(f, attachments_by_file[f.id]) for f in files]

    def get(self, project_id: UUID, file_id: UUID) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        attachments = self._store_files.list_by_file(project_id, file_id)
        return self._to_dto(row, attachments)

    def update_attributes(
        self, *, project_id: UUID, file_id: UUID, attributes: dict
    ) -> FileDTO:
        """Updates the default attachment's attributes. (Multi-attachment editing
        is deferred until multi-store-per-project is real.)"""
        if self._files.get(project_id, file_id) is None:
            raise FileNotFoundError(str(file_id))
        attachments = self._store_files.list_by_file(project_id, file_id)
        if not attachments:
            raise FileNotFoundError(str(file_id))
        # update the attachment in the project's default store, falling back
        # to the first attachment if no default exists.
        default_store = self._stores.get_default_for_project(project_id)
        target = next(
            (a for a in attachments if default_store and a.store_id == default_store.id),
            attachments[0],
        )
        self._store_files.set_attributes(target.id, attributes)
        self._session.commit()
        return self.get(project_id, file_id)

    def read(self, project_id: UUID, file_id: UUID) -> tuple[bytes, str, str]:
        """Fetch the original file bytes plus its filename and mime type.
        Used by the download endpoint. Storage backend is opaque — both local
        and GCS implement `.get(key) -> bytes`."""
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        data = self._storage.get(row.storage_key)
        return data, row.filename, row.mime_type

    def delete(self, project_id: UUID, file_id: UUID) -> None:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        self._store_files.delete_all_for_file(project_id, file_id)
        self._storage.delete(row.storage_key)
        self._files.delete(row)
        self._session.commit()

    def list_chunks(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        store_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[ChunkPreviewDTO]:
        if self._files.get(project_id, file_id) is None:
            raise FileNotFoundError(str(file_id))
        rows = self._chunks.list_by_file(project_id, file_id, store_id, limit, offset)
        return [ChunkPreviewDTO.model_validate(r) for r in rows]

    def get_chunk_context(
        self, *, project_id: UUID, chunk_id: UUID, window: int = 1
    ) -> list[ChunkPreviewDTO]:
        """Return the cited chunk plus its `±window` neighbours from the same
        StoreFile. Caller can identify the cited chunk by matching `chunk_id`
        in the returned list. Raises `ChunkNotFoundError` if the chunk is
        gone (file deleted or re-ingested under a new StoreFile)."""
        rows = self._chunks.find_around(project_id, chunk_id, window)
        if not rows:
            raise ChunkNotFoundError(str(chunk_id))
        return [ChunkPreviewDTO.model_validate(r) for r in rows]

    @staticmethod
    def _to_dto(file_row: File, attachments: list[StoreFile]) -> FileDTO:
        return FileDTO(
            id=file_row.id,
            project_id=file_row.project_id,
            folder_id=file_row.folder_id,
            folder_path=file_row.folder_path,
            filename=file_row.filename,
            mime_type=file_row.mime_type,
            byte_size=file_row.byte_size,
            sha256=file_row.sha256,
            storage_key=file_row.storage_key,
            created_at=file_row.created_at,
            attachments=[StoreFileDTO.model_validate(a) for a in attachments],
        )
