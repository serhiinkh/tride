from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.models import DocumentMetadata, File, StoreFile


@dataclass(frozen=True)
class DocumentCandidate:
    file_id: UUID
    filename: str
    folder_path: str
    document_kind: str | None
    artifact_role: str | None
    event_at: datetime | None
    effective_at: datetime | None
    source_modified_at: datetime | None
    metadata_text: str


class DocumentMetadataRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def upsert(self, row: DocumentMetadata) -> None:
        values = {
            "file_id": row.file_id,
            "project_id": row.project_id,
            "document_kind": row.document_kind,
            "artifact_role": row.artifact_role,
            "event_at": row.event_at,
            "effective_at": row.effective_at,
            "source_created_at": row.source_created_at,
            "source_modified_at": row.source_modified_at,
            "entities": row.entities,
            "topics": row.topics,
            "status_signals": row.status_signals,
            "metadata_text": row.metadata_text,
            "confidence": row.confidence,
        }
        stmt = insert(DocumentMetadata).values(**values)
        update_values = {**values, "extracted_at": func.now()}
        self._s.execute(
            stmt.on_conflict_do_update(
                index_elements=[DocumentMetadata.file_id],
                set_=update_values,
            )
        )

    def delete_for_file(self, file_id: UUID) -> None:
        self._s.execute(delete(DocumentMetadata).where(DocumentMetadata.file_id == file_id))

    def exists_for_file(self, file_id: UUID) -> bool:
        return (
            self._s.execute(
                select(DocumentMetadata.file_id).where(DocumentMetadata.file_id == file_id)
            ).scalar_one_or_none()
            is not None
        )

    def get_by_file_id(self, project_id: UUID, file_id: UUID) -> DocumentMetadata | None:
        return self._s.execute(
            select(DocumentMetadata).where(
                DocumentMetadata.project_id == project_id,
                DocumentMetadata.file_id == file_id,
            )
        ).scalar_one_or_none()

    def topics_by_file_ids(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, list[str]]:
        if not file_ids:
            return {}
        return dict(
            self._s.execute(
                select(DocumentMetadata.file_id, DocumentMetadata.topics).where(
                    DocumentMetadata.project_id == project_id,
                    DocumentMetadata.file_id.in_(file_ids),
                )
            ).all()
        )

    def tag_vocabulary(self, project_id: UUID, limit: int = 100) -> list[str]:
        topics = select(func.jsonb_array_elements_text(DocumentMetadata.topics).label("tag")).where(
            DocumentMetadata.project_id == project_id
        )
        categories = select(StoreFile.label.label("tag")).where(
            StoreFile.project_id == project_id, StoreFile.label.is_not(None)
        )
        return list(self._s.scalars(topics.union(categories).order_by("tag").limit(limit)))

    def find_candidates(
        self,
        *,
        project_id: UUID,
        query_terms: list[str],
        document_kinds: list[str] | None = None,
        event_at_start: datetime | None = None,
        event_at_end: datetime | None = None,
        order_latest: bool = False,
        limit: int | None = 100,
    ) -> list[DocumentCandidate]:
        stmt = (
            select(
                DocumentMetadata.file_id,
                File.filename,
                File.folder_path,
                DocumentMetadata.document_kind,
                DocumentMetadata.artifact_role,
                DocumentMetadata.event_at,
                DocumentMetadata.effective_at,
                DocumentMetadata.source_modified_at,
                DocumentMetadata.metadata_text,
            )
            .join(File, File.id == DocumentMetadata.file_id)
            .where(
                DocumentMetadata.project_id == project_id,
                File.archived_at.is_(None),
            )
        )
        if document_kinds:
            stmt = stmt.where(DocumentMetadata.document_kind.in_(document_kinds))
        # Many documents have only one of the two dates.
        document_date = func.coalesce(DocumentMetadata.event_at, DocumentMetadata.effective_at)
        if event_at_start is not None:
            stmt = stmt.where(document_date >= event_at_start)
        if event_at_end is not None:
            stmt = stmt.where(document_date < event_at_end)
        if query_terms:
            clauses = []
            for term in query_terms:
                pattern = f"%{term}%"
                clauses.append(
                    or_(
                        File.filename.ilike(pattern),
                        File.folder_path.ilike(pattern),
                        DocumentMetadata.document_kind.ilike(pattern),
                        DocumentMetadata.artifact_role.ilike(pattern),
                        DocumentMetadata.metadata_text.ilike(pattern),
                    )
                )
            stmt = stmt.where(and_(*clauses))
        if order_latest:
            stmt = stmt.order_by(
                document_date.desc().nulls_last(),
                DocumentMetadata.source_modified_at.desc().nulls_last(),
                File.created_at.desc(),
            )
        else:
            stmt = stmt.order_by(File.created_at.desc())
        rows = self._s.execute(stmt.limit(limit)).all()
        return [
            DocumentCandidate(
                file_id=row[0],
                filename=row[1],
                folder_path=row[2],
                document_kind=row[3],
                artifact_role=row[4],
                event_at=row[5],
                effective_at=row[6],
                source_modified_at=row[7],
                metadata_text=row[8],
            )
            for row in rows
        ]
