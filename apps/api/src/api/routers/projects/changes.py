"""A project's change history. Any member can read it, as with files."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_project_change_service
from api.dto import ProjectChangeDTO
from api.schemas import (
    EditableTextOut,
    ProjectChangeContentOut,
    ProjectChangeOut,
    ProjectChangeRestore,
    ProjectChangesOut,
)
from api.services import (
    DefaultStoreMissingError,
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileConflictError,
    FileNotFoundError,
    FileTooLargeError,
    ProjectChangeNotFoundError,
    ProjectChangeService,
)
from engine.services import Actor

router = APIRouter(
    prefix="/v1/projects/{project_id}/changes",
    tags=["change history"],
)


@router.get("", response_model=ProjectChangesOut)
def list_changes(
    file_id: UUID | None = Query(default=None),
    decisions_only: bool = Query(
        default=False, description="Only applied, dismissed and reopened suggestions."
    ),
    before_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    member: MemberContext = Depends(require_project_member()),
    changes: ProjectChangeService = Depends(get_project_change_service),
) -> ProjectChangesOut:
    """Newest first."""
    page = changes.list(
        member.project_id,
        limit=limit,
        file_id=file_id,
        before_number=before_number,
        decisions_only=decisions_only,
    )
    return ProjectChangesOut(
        changes=[_to_out(dto) for dto in page.changes],
        next_before_number=page.next_before_number,
    )


@router.get("/{number}/content", response_model=ProjectChangeContentOut)
def get_change_content(
    number: int,
    member: MemberContext = Depends(require_project_member()),
    changes: ProjectChangeService = Depends(get_project_change_service),
) -> ProjectChangeContentOut:
    """The text before and after a change to a Markdown or text file."""
    try:
        dto = changes.content(member.project_id, number)
    except ProjectChangeNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "saved version not found")
    except EditableTextDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "file is not valid UTF-8")
    return ProjectChangeContentOut(**dto.model_dump())


@router.post("/{number}/restore", response_model=EditableTextOut)
def restore_version(
    number: int,
    body: ProjectChangeRestore,
    member: MemberContext = Depends(require_project_member()),
    changes: ProjectChangeService = Depends(get_project_change_service),
) -> EditableTextOut:
    """Save this version's content as the newest version of its file."""
    try:
        content, sha256 = changes.restore(
            project_id=member.project_id,
            number=number,
            expected_sha256=body.expected_sha256,
            actor=Actor.web(member.user.id),
            reason=body.reason,
        )
    except ProjectChangeNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "saved version not found")
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    except EditableTextUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "only direct-uploaded Markdown and text files are editable",
        )
    except EditableTextDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "file is not valid UTF-8")
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    except FileConflictError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")
    return EditableTextOut(content=content, sha256=sha256)


def _to_out(dto: ProjectChangeDTO) -> ProjectChangeOut:
    return ProjectChangeOut(
        **dto.model_dump(exclude={"version_key"}), has_content=dto.version_key is not None
    )
