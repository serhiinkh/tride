"""The wire form of a file, shared by the project and Drive file lists."""

from api.dto.file import FileDTO
from api.schemas import AttachmentOut, FileOut


def file_out(dto: FileDTO) -> FileOut:
    return FileOut(
        id=dto.id,
        project_id=dto.project_id,
        folder_id=dto.folder_id,
        folder_path=dto.folder_path,
        folder_display_path=dto.folder_display_path,
        filename=dto.filename,
        mime_type=dto.mime_type,
        byte_size=dto.byte_size,
        sha256=dto.sha256,
        source_type=dto.source_type,
        source_provider=dto.source_provider,
        external_id=dto.external_id,
        created_at=dto.created_at,
        archived_at=dto.archived_at,
        tags=dto.tags,
        document_kind=dto.document_kind,
        note_count=dto.note_count,
        is_public=dto.is_public,
        attachments=[
            AttachmentOut(
                id=a.id,
                store_id=a.store_id,
                status=a.status,
                attributes=a.attributes,
                chunking_strategy=a.chunking_strategy,
                pending_chunk_count=a.pending_chunk_count,
                error=a.error,
                summary=a.summary,
                label=a.label,
                summary_error=a.summary_error,
                created_at=a.created_at,
                completed_at=a.completed_at,
            )
            for a in dto.attachments
        ],
    )
