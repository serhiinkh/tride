from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.services.file_service import FileNotFoundError
from api.services.vector_store_service import VectorStoreNotFoundError
from api.dto import VectorStoreFileDTO
from engine.models import VectorStoreFile
from engine.queues import get_queue
from api.repositories import VectorStoreRepository
from engine.repositories import FileRepository, VectorStoreFileRepository


class AttachmentNotFoundError(LookupError):
    """Raised when no VSF matches (workspace, store, vsf_id)."""


class AttachmentService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._stores = VectorStoreRepository(session)
        self._files = FileRepository(session)
        self._vsfs = VectorStoreFileRepository(session)
        self._queue = get_queue()

    def attach(
        self,
        *,
        workspace_id: UUID,
        store_id: UUID,
        file_id: UUID,
        attributes: dict[str, Any],
        chunking_strategy: dict[str, Any],
    ) -> VectorStoreFileDTO:
        self._require_store(workspace_id, store_id)
        self._require_file(workspace_id, file_id)

        vsf = VectorStoreFile(
            workspace_id=workspace_id,
            vector_store_id=store_id,
            file_id=file_id,
            attributes=attributes,
            chunking_strategy=chunking_strategy,
            status="in_progress",
        )
        self._vsfs.add(vsf)
        self._session.commit()
        self._queue.enqueue("ingest_job", {"vsf_id": str(vsf.id)})
        return VectorStoreFileDTO.model_validate(vsf)

    def attach_batch(
        self,
        *,
        workspace_id: UUID,
        store_id: UUID,
        items: list[dict[str, Any]],
    ) -> list[VectorStoreFileDTO]:
        """`items` entries: {file_id: UUID, attributes: dict, chunking_strategy: dict}."""
        self._require_store(workspace_id, store_id)

        created: list[VectorStoreFile] = []
        for item in items:
            self._require_file(workspace_id, item["file_id"])
            vsf = VectorStoreFile(
                workspace_id=workspace_id,
                vector_store_id=store_id,
                file_id=item["file_id"],
                attributes=item["attributes"],
                chunking_strategy=item["chunking_strategy"],
                status="in_progress",
            )
            self._vsfs.add(vsf)
            self._session.flush()  # populate vsf.id
            created.append(vsf)
        self._session.commit()

        for vsf in created:
            self._queue.enqueue("ingest_job", {"vsf_id": str(vsf.id)})
        return [VectorStoreFileDTO.model_validate(v) for v in created]

    def list(
        self,
        *,
        workspace_id: UUID,
        store_id: UUID,
        status: str | None = None,
    ) -> list[VectorStoreFileDTO]:
        self._require_store(workspace_id, store_id)
        rows = self._vsfs.list_by_store(workspace_id, store_id, status=status)
        return [VectorStoreFileDTO.model_validate(r) for r in rows]

    def get(
        self, *, workspace_id: UUID, store_id: UUID, vsf_id: UUID
    ) -> VectorStoreFileDTO:
        return VectorStoreFileDTO.model_validate(
            self._require_vsf(workspace_id, store_id, vsf_id)
        )

    def update_attributes(
        self,
        *,
        workspace_id: UUID,
        store_id: UUID,
        vsf_id: UUID,
        attributes: dict[str, Any],
    ) -> VectorStoreFileDTO:
        vsf = self._require_vsf(workspace_id, store_id, vsf_id)
        self._vsfs.set_attributes(vsf.id, attributes)
        self._session.commit()
        self._session.refresh(vsf)
        return VectorStoreFileDTO.model_validate(vsf)

    def detach(self, *, workspace_id: UUID, store_id: UUID, vsf_id: UUID) -> None:
        vsf = self._require_vsf(workspace_id, store_id, vsf_id)
        self._vsfs.delete(vsf)
        self._session.commit()

    # --- internal guards ---

    def _require_store(self, workspace_id: UUID, store_id: UUID) -> None:
        if self._stores.find_by_workspace_and_id(workspace_id, store_id) is None:
            raise VectorStoreNotFoundError(str(store_id))

    def _require_file(self, workspace_id: UUID, file_id: UUID) -> None:
        if self._files.get(workspace_id, file_id) is None:
            raise FileNotFoundError(str(file_id))

    def _require_vsf(
        self, workspace_id: UUID, store_id: UUID, vsf_id: UUID
    ) -> VectorStoreFile:
        row = self._vsfs.find_by_id_in_store(workspace_id, store_id, vsf_id)
        if row is None:
            raise AttachmentNotFoundError(str(vsf_id))
        return row
