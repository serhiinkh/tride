from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.auth.membership import MemberContext, require_project_member
from api.dependencies import get_suggested_update_service
from api.schemas import (
    SuggestedUpdateStatus,
    SuggestedUpdateApply,
    SuggestedUpdateCreate,
    SuggestedUpdateOut,
    SuggestedUpdatePreviewOut,
    SuggestedUpdateStatusUpdate,
)
from api.services import (
    DefaultStoreMissingError,
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileConflictError,
    FileTooLargeError,
    SuggestedUpdateInvalidError,
    SuggestedUpdateNotFoundError,
    SuggestedUpdateService,
)
from engine.services import Actor

router = APIRouter(
    prefix="/v1/projects/{project_id}/suggested-updates",
    tags=["suggested updates"],
)


@router.post("", response_model=SuggestedUpdateOut, status_code=status.HTTP_201_CREATED)
def create_suggested_update(
    body: SuggestedUpdateCreate,
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> SuggestedUpdateOut:
    try:
        dto = suggested_updates.create(
            project_id=member.project_id,
            target_file_id=body.target_file_id,
            title=body.title,
            patch=body.patch,
            reason=body.reason,
            citations=body.citations,
            source_user_id=member.user.id,
        )
    except SuggestedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "target file not found")
    except SuggestedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.get("", response_model=list[SuggestedUpdateOut])
def list_suggested_updates(
    status_filter: SuggestedUpdateStatus | None = Query(default=None, alias="status"),
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> list[SuggestedUpdateOut]:
    try:
        rows = suggested_updates.list(member.project_id, status=status_filter)
    except SuggestedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return [_to_out(dto) for dto in rows]


@router.get("/{suggested_update_id}", response_model=SuggestedUpdateOut)
def get_suggested_update(
    suggested_update_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> SuggestedUpdateOut:
    try:
        dto = suggested_updates.get(member.project_id, suggested_update_id)
    except SuggestedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "suggested update not found")
    return _to_out(dto)


@router.get("/{suggested_update_id}/preview", response_model=SuggestedUpdatePreviewOut)
def preview_suggested_update(
    suggested_update_id: UUID,
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> SuggestedUpdatePreviewOut:
    try:
        preview = suggested_updates.preview(member.project_id, suggested_update_id)
    except SuggestedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "suggested update not found")
    return SuggestedUpdatePreviewOut(
        state=preview.state,
        before=preview.before,
        after=preview.after,
        sha256=preview.sha256,
    )


@router.patch("/{suggested_update_id}", response_model=SuggestedUpdateOut)
def update_suggested_update_status(
    suggested_update_id: UUID,
    body: SuggestedUpdateStatusUpdate,
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> SuggestedUpdateOut:
    try:
        dto = suggested_updates.set_status(
            project_id=member.project_id,
            suggested_update_id=suggested_update_id,
            status=body.status,
            actor=Actor.web(member.user.id),
            reason=body.reason,
        )
    except SuggestedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "suggested update not found")
    except SuggestedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return _to_out(dto)


@router.post("/{suggested_update_id}/apply", response_model=SuggestedUpdateOut)
def apply_suggested_update(
    suggested_update_id: UUID,
    body: SuggestedUpdateApply | None = None,
    member: MemberContext = Depends(require_project_member()),
    suggested_updates: SuggestedUpdateService = Depends(get_suggested_update_service),
) -> SuggestedUpdateOut:
    try:
        dto = suggested_updates.apply(
            project_id=member.project_id,
            suggested_update_id=suggested_update_id,
            actor=Actor.web(member.user.id),
            overwrite_sha256=body.overwrite_sha256 if body else None,
        )
    except SuggestedUpdateNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "suggested update not found")
    except SuggestedUpdateInvalidError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except EditableTextUnsupportedError:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "only direct-uploaded Markdown and text files can be applied automatically",
        )
    except EditableTextDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "file is not valid UTF-8")
    except FileConflictError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except FileTooLargeError as e:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(e))
    except DefaultStoreMissingError:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "project default store missing")
    return _to_out(dto)


def _to_out(dto) -> SuggestedUpdateOut:
    return SuggestedUpdateOut(
        id=dto.id,
        project_id=dto.project_id,
        target_file_id=dto.target_file_id,
        target_file_sha256=dto.target_file_sha256,
        status=dto.status,
        title=dto.title,
        patch=dto.patch,
        reason=dto.reason,
        citations=dto.citations,
        source_client_id=dto.source_client_id,
        source_user_id=dto.source_user_id,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
        status_changed_at=dto.status_changed_at,
    )
