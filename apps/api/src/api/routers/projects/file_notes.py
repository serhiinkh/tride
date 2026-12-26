"""Notes on files that Tride cannot edit. Applying a suggestion adds one."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_file_note_service
from api.schemas import FileNoteOut
from api.services import FileNoteNotFoundError, FileNoteService, FileNotFoundError
from engine.services import Actor

router = APIRouter(
    prefix="/v1/projects/{project_id}/files/{file_id}/notes",
    tags=["file notes"],
)


@router.get("", response_model=list[FileNoteOut])
def list_file_notes(
    file_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    notes: FileNoteService = Depends(get_file_note_service),
) -> list[FileNoteOut]:
    """Newest first."""
    try:
        rows = notes.list(member.project_id, file_id)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    return [FileNoteOut(**row.model_dump()) for row in rows]


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_file_note(
    file_id: UUID,
    note_id: UUID,
    reason: str | None = Query(default=None, max_length=2000),
    member: MemberContext = Depends(require_project_member()),
    notes: FileNoteService = Depends(get_file_note_service),
) -> None:
    try:
        notes.remove(
            member.project_id, file_id, note_id, actor=Actor.web(member.user.id), reason=reason
        )
    except FileNoteNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "note not found")
