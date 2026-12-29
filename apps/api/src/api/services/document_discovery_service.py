from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import FileDTO, StoreFileDTO
from api.services.connected_source_browser_service import (
    ConnectedSourceBrowserNotFoundError,
    ConnectedSourceBrowserService,
)
from api.services.file_service import FileNotFoundError, FileService
from engine.document_dates import format_date
from engine.models import DocumentMetadata
from engine.repositories import (
    ChunkRepository,
    ConnectedSourceItemRepository,
    ConnectedSourceRepository,
    DocumentCandidate,
    DocumentMetadataRepository,
)
from engine.services import ConnectedSourceDTO, readable_error

_DISCOVERY_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "before",
        "document",
        "documents",
        "file",
        "files",
        "from",
        "have",
        "into",
        "last",
        "latest",
        "meeting",
        "meetings",
        "notes",
        "show",
        "that",
        "the",
        "this",
        "what",
        "was",
        "when",
        "where",
        "with",
        "you",
    }
)


class DocumentDiscoveryNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class ProjectDocumentTreeDTO:
    sources: list[dict]
    folders: list[dict]
    files: list[dict]
    total_file_count: int


@dataclass(frozen=True)
class ConnectedSourceDocumentTreeDTO:
    source: dict
    current_folder: dict | None
    breadcrumbs: list[dict]
    folders: list[dict]
    files: list[dict]


@dataclass(frozen=True)
class DocumentCardDTO:
    file: dict
    source: dict | None
    metadata: dict | None
    attachments: list[dict]


@dataclass(frozen=True)
class DocumentSearchDTO:
    query: str
    filters: dict
    documents: list[dict]


class DocumentDiscoveryService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileService(session)
        self._chunks = ChunkRepository(session)
        self._sources = ConnectedSourceRepository(session)
        self._items = ConnectedSourceItemRepository(session)
        self._metadata = DocumentMetadataRepository(session)
        self._connected_browser = ConnectedSourceBrowserService(session)

    def list_project_tree(
        self,
        project_id: UUID,
        *,
        limit: int = 100,
    ) -> ProjectDocumentTreeDTO:
        bounded_limit = _bounded_limit(limit, default=100, maximum=500)
        files = self._files.list(project_id, active_only=True)
        shown = self._connected_browser.visible_source_ids(project_id)
        sources = [
            {**_normalise_source(source), "last_error": readable_error(self._session, source)}
            for source in self._sources.list_by_project(project_id)
            if source.id in shown
        ]
        folders = _folder_summaries(files)
        return ProjectDocumentTreeDTO(
            sources=sources,
            folders=folders[:bounded_limit],
            files=[self._normalise_file_entry(file) for file in files[:bounded_limit]],
            total_file_count=len(files),
        )

    def list_connected_source_tree(
        self,
        *,
        project_id: UUID,
        source_id: UUID,
        parent_item_id: UUID | None = None,
    ) -> ConnectedSourceDocumentTreeDTO:
        try:
            tree = self._connected_browser.list_items(
                project_id=project_id,
                source_id=source_id,
                parent_item_id=parent_item_id,
            )
        except ConnectedSourceBrowserNotFoundError as e:
            raise DocumentDiscoveryNotFoundError(str(source_id)) from e
        return ConnectedSourceDocumentTreeDTO(
            source=_normalise_connected_source_dto(tree.source),
            current_folder=(
                _normalise_connected_folder(tree.current_folder)
                if tree.current_folder is not None
                else None
            ),
            breadcrumbs=[_normalise_connected_folder(item) for item in tree.breadcrumbs],
            folders=[_normalise_connected_folder(item) for item in tree.folders],
            files=[
                {
                    **self._normalise_file_entry(entry.file),
                    "connected_source_item": _normalise_connected_file_item(entry.item),
                }
                for entry in tree.file_entries
            ],
        )

    def read_document_card(self, *, project_id: UUID, file_id: UUID) -> DocumentCardDTO:
        try:
            file = self._files.get(project_id, file_id)
        except FileNotFoundError as e:
            raise DocumentDiscoveryNotFoundError(str(file_id)) from e
        metadata = self._metadata.get_by_file_id(project_id, file_id)
        return DocumentCardDTO(
            file=self._normalise_file_entry(file),
            source=self._normalise_source_for_file(file),
            metadata=_normalise_document_metadata(metadata) if metadata is not None else None,
            attachments=[self._normalise_attachment(attachment) for attachment in file.attachments],
        )

    def search_documents(
        self,
        *,
        project_id: UUID,
        query: str,
        limit: int = 20,
        document_kind: str | None = None,
        event_at_start: datetime | None = None,
        event_at_end: datetime | None = None,
        order_latest: bool = True,
    ) -> DocumentSearchDTO:
        bounded_limit = _bounded_limit(limit, default=20, maximum=100)
        document_kinds = [document_kind] if document_kind else None
        candidates = self._metadata.find_candidates(
            project_id=project_id,
            query_terms=_query_terms(query),
            document_kinds=document_kinds,
            event_at_start=event_at_start,
            event_at_end=event_at_end,
            order_latest=order_latest,
            limit=bounded_limit,
        )
        return DocumentSearchDTO(
            query=query,
            filters={
                "document_kind": document_kind,
                "event_at_start": event_at_start.isoformat() if event_at_start else None,
                "event_at_end": event_at_end.isoformat() if event_at_end else None,
                "order_latest": order_latest,
            },
            documents=[_normalise_candidate(candidate) for candidate in candidates],
        )

    def _normalise_file_entry(self, file: FileDTO) -> dict:
        best = _best_attachment(file.attachments)
        return {
            "file_id": str(file.id),
            "filename": file.filename,
            "folder_path": file.folder_display_path or file.folder_path,
            "mime_type": file.mime_type,
            "byte_size": file.byte_size,
            "source_type": file.source_type,
            "source_provider": file.source_provider,
            "external_id": file.external_id,
            "sha256": file.sha256,
            "status": best.status if best is not None else None,
            "label": best.label if best is not None else None,
            "summary": best.summary if best is not None else None,
            "created_at": file.created_at.isoformat(),
        }

    def _normalise_attachment(self, attachment: StoreFileDTO) -> dict:
        return {
            "store_file_id": str(attachment.id),
            "store_id": str(attachment.store_id),
            "status": attachment.status,
            "chunk_count": self._chunks.count_by_store_file(attachment.id),
            "pending_chunk_count": attachment.pending_chunk_count,
            "label": attachment.label,
            "summary": attachment.summary,
            "completed_at": attachment.completed_at.isoformat()
            if attachment.completed_at
            else None,
            "error": attachment.error,
        }

    def _normalise_source_for_file(self, file: FileDTO) -> dict | None:
        if file.source_type == "direct_upload":
            return {"source_type": "direct_upload", "folder_path": file.folder_display_path}
        item = self._items.get_by_file_id(file.id)
        if item is None:
            return {
                "source_type": file.source_type,
                "source_provider": file.source_provider,
                "external_id": file.external_id,
                "folder_path": file.folder_display_path,
            }
        source = self._sources.get(file.project_id, item.connected_source_id)
        return {
            "source_type": file.source_type,
            "source_provider": file.source_provider,
            "connected_source_id": str(item.connected_source_id),
            "connected_source_name": source.display_name if source is not None else None,
            "connected_source_item_id": str(item.id),
            "external_id": item.external_id,
            "display_path": item.display_path,
            "provider_mime_type": item.provider_mime_type,
            "content_mime_type": item.content_mime_type,
            "sync_status": item.sync_status,
            "last_synced_at": item.last_synced_at.isoformat() if item.last_synced_at else None,
        }


def _query_terms(query: str) -> list[str]:
    terms: list[str] = []
    for raw in query.lower().replace("_", " ").replace("-", " ").split():
        term = "".join(ch for ch in raw if ch.isalnum())
        if len(term) < 3 or term in _DISCOVERY_STOPWORDS:
            continue
        if term not in terms:
            terms.append(term)
        if len(terms) >= 6:
            break
    return terms


def _bounded_limit(value: int, *, default: int, maximum: int) -> int:
    if value <= 0:
        return default
    return min(value, maximum)


def _best_attachment(attachments: list[StoreFileDTO]) -> StoreFileDTO | None:
    return next(
        (item for item in attachments if item.status == "completed"),
        attachments[0] if attachments else None,
    )


def _folder_summaries(files: list[FileDTO]) -> list[dict]:
    counts: dict[str, int] = {}
    for file in files:
        path = file.folder_display_path or file.folder_path or "/"
        if path == "/":
            continue
        counts[path] = counts.get(path, 0) + 1
    return [{"folder_path": path, "file_count": count} for path, count in sorted(counts.items())]


def _normalise_source(source) -> dict:
    return {
        "source_id": str(source.id),
        "provider": source.provider,
        "display_name": source.display_name,
        "status": source.status,
        "root_name": source.root_name,
        "last_sync_at": source.last_sync_at.isoformat() if source.last_sync_at else None,
        "next_sync_at": source.next_sync_at.isoformat() if source.next_sync_at else None,
    }


def _normalise_connected_source_dto(source: ConnectedSourceDTO) -> dict:
    return {
        "source_id": str(source.id),
        "provider": source.provider,
        "display_name": source.display_name,
        "status": source.status,
        "root_name": source.root_name,
        "last_sync_at": source.last_sync_at.isoformat() if source.last_sync_at else None,
        "next_sync_at": source.next_sync_at.isoformat() if source.next_sync_at else None,
        "last_error": source.last_error,
    }


def _normalise_connected_folder(item) -> dict:
    return {
        "item_id": str(item.id),
        "name": item.name,
        "display_path": item.display_path,
        "sync_status": item.sync_status,
        "ignored": item.ignored_at is not None,
        "last_synced_at": item.last_synced_at.isoformat() if item.last_synced_at else None,
    }


def _normalise_connected_file_item(item) -> dict:
    return {
        "item_id": str(item.id),
        "name": item.name,
        "display_path": item.display_path,
        "sync_status": item.sync_status,
        "ignored": item.ignored_at is not None,
        "last_synced_at": item.last_synced_at.isoformat() if item.last_synced_at else None,
    }


def _normalise_document_metadata(row: DocumentMetadata) -> dict:
    return {
        "document_kind": row.document_kind,
        "artifact_role": row.artifact_role,
        "event_at": format_date(row.event_at, row.event_precision),
        "effective_at": format_date(row.effective_at, row.effective_precision),
        "source_created_at": row.source_created_at.isoformat() if row.source_created_at else None,
        "source_modified_at": row.source_modified_at.isoformat()
        if row.source_modified_at
        else None,
        "entities": list(row.entities or []),
        "topics": list(row.topics or []),
        "status_signals": list(row.status_signals or []),
        "metadata_text": row.metadata_text,
        "confidence": row.confidence,
        "extracted_at": row.extracted_at.isoformat(),
    }


def _normalise_candidate(candidate: DocumentCandidate) -> dict:
    return {
        "file_id": str(candidate.file_id),
        "filename": candidate.filename,
        "folder_path": candidate.folder_path,
        "document_kind": candidate.document_kind,
        "artifact_role": candidate.artifact_role,
        "event_at": format_date(candidate.event_at, candidate.event_precision),
        "effective_at": format_date(candidate.effective_at, candidate.effective_precision),
        "source_modified_at": candidate.source_modified_at.isoformat()
        if candidate.source_modified_at
        else None,
        "metadata_text": candidate.metadata_text,
    }
