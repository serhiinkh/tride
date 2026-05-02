from __future__ import annotations

import hashlib
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.dto import ChunkPreviewDTO, FileDTO
from engine.models import File
from engine.repositories import (
    ChunkRepository,
    FileRepository,
    VectorStoreFileRepository,
)
from engine.storage import get_file_storage


class FileTooLargeError(ValueError):
    """Raised when an uploaded file exceeds `settings.max_file_bytes`."""


class FileNotFoundError(LookupError):
    """Raised when a file lookup misses inside the workspace."""


class FileAttachedError(RuntimeError):
    """Raised on delete when the file is attached to one or more vector stores
    and `force=False`."""

    def __init__(self, attached_store_ids: list[UUID]) -> None:
        super().__init__("file is attached to vector stores")
        self.attached_store_ids = attached_store_ids


class FileService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._chunks = ChunkRepository(session)
        self._vsfs = VectorStoreFileRepository(session)
        self._storage = get_file_storage()

    def upload(
        self,
        *,
        workspace_id: UUID,
        filename: str,
        mime_type: str,
        data: bytes,
    ) -> FileDTO:
        max_bytes = get_settings().max_file_bytes
        if len(data) > max_bytes:
            raise FileTooLargeError(f"file exceeds max size of {max_bytes} bytes")

        sha = hashlib.sha256(data).hexdigest()
        existing = self._files.find_by_sha(workspace_id, sha)
        if existing is not None:
            return FileDTO.model_validate(existing)

        file_id = uuid4()
        storage_key = f"{workspace_id}/{file_id}"
        self._storage.put(storage_key, data, mime_type)

        row = File(
            id=file_id,
            workspace_id=workspace_id,
            filename=filename,
            mime_type=mime_type,
            byte_size=len(data),
            sha256=sha,
            storage_key=storage_key,
        )
        self._files.add(row)
        self._session.commit()
        return FileDTO.model_validate(row)

    def list(self, workspace_id: UUID) -> list[FileDTO]:
        return [
            FileDTO.model_validate(r) for r in self._files.list_by_workspace(workspace_id)
        ]

    def get(self, workspace_id: UUID, file_id: UUID) -> FileDTO:
        row = self._files.get(workspace_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        return FileDTO.model_validate(row)

    def delete(self, workspace_id: UUID, file_id: UUID, *, force: bool = False) -> None:
        row = self._files.get(workspace_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))

        attached = self._vsfs.list_attached_store_ids_for_file(workspace_id, file_id)
        if attached and not force:
            raise FileAttachedError(attached)
        if attached:
            self._vsfs.delete_all_for_file(workspace_id, file_id)

        self._storage.delete(row.storage_key)
        self._files.delete(row)
        self._session.commit()

    def list_chunks(
        self,
        *,
        workspace_id: UUID,
        file_id: UUID,
        vector_store_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[ChunkPreviewDTO]:
        if self._files.get(workspace_id, file_id) is None:
            raise FileNotFoundError(str(file_id))
        rows = self._chunks.list_by_file(
            workspace_id, file_id, vector_store_id, limit, offset
        )
        return [ChunkPreviewDTO.model_validate(r) for r in rows]
