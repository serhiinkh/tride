from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import SuggestedUpdateDTO
from api.repositories import SuggestedUpdateRepository
from api.services.file_service import FileConflictError, FileService
from api.text_patch import PatchApplyError, apply_unified_diff
from engine.models import SuggestedUpdate
from engine.repositories import FileRepository

SuggestedUpdateStatus = Literal["open", "resolved", "dismissed"]
SUGGESTED_UPDATE_STATUSES: set[str] = {"open", "resolved", "dismissed"}


class SuggestedUpdateNotFoundError(LookupError):
    pass


class SuggestedUpdateInvalidError(ValueError):
    pass


class SuggestedUpdateService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._suggested_updates = SuggestedUpdateRepository(session)

    def create(
        self,
        *,
        project_id: UUID,
        target_file_id: UUID,
        title: str,
        problem: str,
        suggested_content: str | None = None,
        patch: str | None = None,
        rationale: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        source_client_id: str | None = None,
        source_user_id: UUID | None = None,
    ) -> SuggestedUpdateDTO:
        file_row = self._files.get(project_id, target_file_id)
        if file_row is None:
            raise SuggestedUpdateNotFoundError(str(target_file_id))
        if not (suggested_content or patch):
            raise SuggestedUpdateInvalidError("suggested_content or patch is required")
        now = _now()
        suggested_update = SuggestedUpdate(
            project_id=project_id,
            target_file_id=target_file_id,
            target_file_sha256=file_row.sha256,
            status="open",
            title=title,
            problem=problem,
            suggested_content=suggested_content,
            patch=patch,
            rationale=rationale,
            citations=citations or [],
            source_client_id=source_client_id,
            source_user_id=source_user_id,
            updated_at=now,
        )
        self._suggested_updates.add(suggested_update)
        self._session.commit()
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)

    def apply(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
    ) -> SuggestedUpdateDTO:
        suggested_update = self._suggested_updates.get(project_id, suggested_update_id)
        if suggested_update is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        if suggested_update.status != "open":
            raise SuggestedUpdateInvalidError("only open suggested updates can be applied")

        files = FileService(self._session)
        content, current_sha256 = files.read_editable_text(
            project_id,
            suggested_update.target_file_id,
        )
        if current_sha256 != suggested_update.target_file_sha256:
            raise FileConflictError("file changed since suggested update was created")

        if suggested_update.patch:
            try:
                next_content = apply_unified_diff(content, suggested_update.patch)
            except PatchApplyError as e:
                raise SuggestedUpdateInvalidError(
                    f"patch did not apply cleanly: {e}"
                ) from e
        elif suggested_update.suggested_content is not None:
            next_content = suggested_update.suggested_content
        else:
            raise SuggestedUpdateInvalidError("suggested_content or patch is required")

        files.update_editable_text(
            project_id=project_id,
            file_id=suggested_update.target_file_id,
            content=next_content,
            expected_sha256=suggested_update.target_file_sha256,
        )
        self._suggested_updates.set_status(
            suggested_update,
            status="resolved",
            changed_at=_now(),
        )
        self._session.commit()
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)

    def list(
        self,
        project_id: UUID,
        *,
        status: SuggestedUpdateStatus | None = None,
    ) -> list[SuggestedUpdateDTO]:
        if status is not None and status not in SUGGESTED_UPDATE_STATUSES:
            raise SuggestedUpdateInvalidError("invalid suggested update status")
        return [
            SuggestedUpdateDTO.model_validate(row)
            for row in self._suggested_updates.list_by_project(project_id, status=status)
        ]

    def set_status(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
        status: SuggestedUpdateStatus,
    ) -> SuggestedUpdateDTO:
        if status not in SUGGESTED_UPDATE_STATUSES:
            raise SuggestedUpdateInvalidError("invalid suggested update status")
        suggested_update = self._suggested_updates.get(project_id, suggested_update_id)
        if suggested_update is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        self._suggested_updates.set_status(
            suggested_update,
            status=status,
            changed_at=_now(),
        )
        self._session.commit()
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)


def _now() -> datetime:
    return datetime.now(timezone.utc)
