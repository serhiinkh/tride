from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import SuggestedUpdateDTO, SuggestedUpdatePreviewDTO
from api.repositories import SuggestedUpdateRepository
from api.services.file_note_service import FileNoteEmptyError, FileNoteService
from api.services.file_service import (
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileConflictError,
    FileNotFoundError,
    FileService,
)
from api.services.project_change_service import ProjectChangeService
from api.text_patch import (
    PatchApplyError,
    apply_unified_diff,
    merge_changes,
)
from engine.models import SuggestedUpdate
from engine.repositories import FileRepository, ProjectChangeRepository
from engine.services import Actor, ChangeRecorder, FileChange

SuggestedUpdateStatus = Literal["open", "resolved", "dismissed"]
SUGGESTED_UPDATE_STATUSES: set[str] = {"open", "resolved", "dismissed"}
_DECISIONS: dict[str, str] = {
    "open": "suggestion_reopened",
    "resolved": "suggestion_resolved",
    "dismissed": "suggestion_dismissed",
}


# In `citations`: this suggestion is a new version of another one.
_REPLACES = "replaces"


class SuggestedUpdateNotFoundError(LookupError):
    pass


class SuggestedUpdateInvalidError(ValueError):
    pass


class SuggestedUpdateService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._suggested_updates = SuggestedUpdateRepository(session)
        self._changes = ChangeRecorder(session)
        self._history = ProjectChangeRepository(session)

    def create(
        self,
        *,
        project_id: UUID,
        target_file_id: UUID,
        title: str,
        patch: str,
        reason: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        source_client_id: str | None = None,
        source_user_id: UUID | None = None,
        replaces_id: UUID | None = None,
    ) -> SuggestedUpdateDTO:
        suggested_update = self.stage(
            project_id=project_id,
            target_file_id=target_file_id,
            title=title,
            patch=patch,
            reason=reason,
            citations=citations,
            source_client_id=source_client_id,
            source_user_id=source_user_id,
            replaces_id=replaces_id,
        )
        self._session.commit()
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)

    def stage(
        self,
        *,
        project_id: UUID,
        target_file_id: UUID,
        title: str,
        patch: str,
        reason: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        source_client_id: str | None = None,
        source_user_id: UUID | None = None,
        replaces_id: UUID | None = None,
    ) -> SuggestedUpdate:
        """Check and add a suggestion without committing. Chat saves it together
        with the answer, whose transaction also holds the chat's lock.

        `replaces_id` is an open suggestion for the same file that this one is a new
        version of. Applying this one closes it."""
        file_row = self._files.get(project_id, target_file_id)
        if file_row is None:
            raise SuggestedUpdateNotFoundError(str(target_file_id))
        if not patch:
            raise SuggestedUpdateInvalidError("patch is required")

        # Validate that the patch parses as a unified diff AND applies
        # cleanly to the current file content. This catches malformed
        # diffs (e.g. missing line numbers in `@@`) and patches written
        # against a stale version of the file before they enter the DB
        # — otherwise broken records accumulate and the reviewer UI has
        # to render them as raw text. Only enforce when the target file
        # is an editable text file; for non-editable targets (binary,
        # connector-synced) the patch is informational so we skip the
        # check.
        try:
            content, _ = FileService(self._session).read_editable_text(
                project_id,
                target_file_id,
            )
        except (
            FileNotFoundError,
            EditableTextUnsupportedError,
            EditableTextDecodeError,
        ):
            # Non-editable target — accept the patch without validation;
            # the reviewer can still inspect it.
            pass
        else:
            try:
                apply_unified_diff(content, patch)
            except PatchApplyError as e:
                raise SuggestedUpdateInvalidError(
                    f"patch did not apply cleanly to the current file: {e}"
                ) from e

        citations = list(citations or [])
        if replaces_id is not None:
            replaced = self._suggested_updates.get(project_id, replaces_id)
            if (
                replaced is None
                or replaced.status != "open"
                or replaced.target_file_id != target_file_id
            ):
                raise SuggestedUpdateInvalidError(
                    "the replaced suggestion must be an open one for the same file"
                )
            citations.append({"kind": _REPLACES, "suggested_update_id": str(replaces_id)})

        now = _now()
        suggested_update = SuggestedUpdate(
            project_id=project_id,
            target_file_id=target_file_id,
            target_file_sha256=file_row.sha256,
            status="open",
            title=title,
            # Suggestions once had a problem and a rationale. The column stays required.
            problem=reason or "",
            patch=patch,
            rationale=reason,
            citations=citations,
            source_client_id=source_client_id,
            source_user_id=source_user_id,
            updated_at=now,
        )
        self._suggested_updates.add(suggested_update)
        return suggested_update

    def apply(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
        actor: Actor,
        reason: str | None = None,
        overwrite_sha256: str | None = None,
    ) -> SuggestedUpdateDTO:
        """Write the change, or add it as a note when Tride cannot edit the file.

        `overwrite_sha256` settles a conflict in favour of the suggestion. It is the
        hash of the file the person looked at, so newer text is never replaced unseen."""
        suggested_update = self._suggested_updates.lock(project_id, suggested_update_id)
        if suggested_update is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        if suggested_update.status != "open":
            raise SuggestedUpdateInvalidError("only open suggested updates can be applied")

        files = FileService(self._session)
        try:
            content, current_sha256 = files.read_editable_text(
                project_id,
                suggested_update.target_file_id,
            )
        except (EditableTextUnsupportedError, EditableTextDecodeError):
            return self._add_note(suggested_update, actor, reason)
        if overwrite_sha256 is not None and overwrite_sha256 != current_sha256:
            raise FileConflictError("the file changed since you looked at it, so check it again")
        next_content, conflict = self._updated_text(suggested_update, content, current_sha256)
        if conflict and overwrite_sha256 is None:
            raise FileConflictError(
                "the same lines changed after this was suggested, so it needs a new version"
            )

        staged = files.stage_editable_text(
            project_id=project_id,
            file_id=suggested_update.target_file_id,
            content=next_content,
            expected_sha256=current_sha256,
            actor=actor,
            suggestion=suggested_update,
            reason=reason,
        )
        self._suggested_updates.set_status(
            suggested_update,
            status="resolved",
            changed_at=_now(),
        )
        self._close_replaced(suggested_update, actor)
        self._session.commit()
        files.finish_editable_text(staged)
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)

    def _add_note(
        self, suggested_update: SuggestedUpdate, actor: Actor, reason: str | None
    ) -> SuggestedUpdateDTO:
        """Tride cannot edit this file, so the correction is kept next to it."""
        notes = FileNoteService(self._session)
        try:
            notes.stage(suggested_update, actor=actor, reason=reason)
        except FileNoteEmptyError as e:
            raise SuggestedUpdateInvalidError(str(e)) from e
        self._suggested_updates.set_status(suggested_update, status="resolved", changed_at=_now())
        self._close_replaced(suggested_update, actor)
        self._session.commit()
        notes.index(suggested_update.target_file_id)
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update).model_copy(
            update={"added_as_note": True}
        )

    def _close_replaced(self, applied: SuggestedUpdate, actor: Actor) -> None:
        """Close the older version of an applied suggestion. The person chose the new
        one, so the reason states that fact and is not a guess about their motives."""
        for citation in applied.citations:
            if citation.get("kind") != _REPLACES:
                continue
            replaced = self._suggested_updates.lock(
                applied.project_id, UUID(citation["suggested_update_id"])
            )
            if replaced is None or replaced.status != "open":
                continue
            file = self._files.get(applied.project_id, replaced.target_file_id)
            if file is None:
                continue
            self._suggested_updates.set_status(replaced, status="dismissed", changed_at=_now())
            self._changes.record(
                applied.project_id,
                actor,
                FileChange(
                    file.id,
                    file.filename,
                    _DECISIONS["dismissed"],
                    suggestion=replaced,
                    reason=f"Replaced by a newer version: {applied.title}",
                ),
            )

    def conflicting_ids(self, project_id: UUID, rows: list[SuggestedUpdateDTO]) -> set[UUID]:
        """Open suggestions whose lines changed since. Files that did not change are skipped."""
        waiting = [row for row in rows if row.status == "open"]
        files = self._files.find_many_by_ids(list({row.target_file_id for row in waiting}))
        hashes = {file.id: file.sha256 for file in files}
        return {
            row.id
            for row in waiting
            if hashes.get(row.target_file_id, row.target_file_sha256) != row.target_file_sha256
            and self.preview(project_id, row.id).state == "conflict"
        }

    def preview(self, project_id: UUID, suggested_update_id: UUID) -> SuggestedUpdatePreviewDTO:
        """What applying would do to the file as it is now."""
        row = self._suggested_updates.get(project_id, suggested_update_id)
        if row is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        try:
            content, sha256 = FileService(self._session).read_editable_text(
                project_id, row.target_file_id
            )
        except FileNotFoundError as e:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id)) from e
        except (EditableTextUnsupportedError, EditableTextDecodeError):
            return SuggestedUpdatePreviewDTO(state="read_only")
        try:
            after, conflict = self._updated_text(row, content, sha256)
        except FileConflictError:
            return SuggestedUpdatePreviewDTO(state="conflict")
        except SuggestedUpdateInvalidError:
            return SuggestedUpdatePreviewDTO(state="invalid")
        return SuggestedUpdatePreviewDTO(
            state="conflict" if conflict else "ready",
            before=content,
            after=after,
            sha256=sha256,
        )

    def _updated_text(self, row: SuggestedUpdate, content: str, sha256: str) -> tuple[str, bool]:
        """The current text with the suggested change, and whether the same lines changed
        since. If they did, the text has the suggested version of those lines."""
        if not row.patch:
            raise SuggestedUpdateInvalidError("patch is required")
        base: str | None = content
        if sha256 != row.target_file_sha256:
            base = ProjectChangeService(self._session).text_with_hash(
                row.project_id, row.target_file_id, row.target_file_sha256
            )
            if base is None:
                raise FileConflictError(
                    "the file changed since, and the version this was suggested for is not saved"
                )
        try:
            return merge_changes(base, content, apply_unified_diff(base, row.patch))
        except PatchApplyError as e:
            raise SuggestedUpdateInvalidError(f"patch did not apply cleanly: {e}") from e

    def get(self, project_id: UUID, suggested_update_id: UUID) -> SuggestedUpdateDTO:
        row = self._suggested_updates.get(project_id, suggested_update_id)
        if row is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        return SuggestedUpdateDTO.model_validate(row)

    def list(
        self,
        project_id: UUID,
        *,
        status: SuggestedUpdateStatus | None = None,
        target_file_id: UUID | None = None,
        limit: int | None = None,
    ) -> list[SuggestedUpdateDTO]:
        if status is not None and status not in SUGGESTED_UPDATE_STATUSES:
            raise SuggestedUpdateInvalidError("invalid suggested update status")
        rows = [
            SuggestedUpdateDTO.model_validate(row)
            for row in self._suggested_updates.list_by_project(
                project_id, status=status, target_file_id=target_file_id, limit=limit
            )
        ]
        reasons = self._history.dismissal_reasons(
            project_id, [row.id for row in rows if row.status == "dismissed"]
        )
        return [
            row.model_copy(update={"dismissal_reason": reasons.get(row.id)}) if reasons else row
            for row in rows
        ]

    def set_status(
        self,
        *,
        project_id: UUID,
        suggested_update_id: UUID,
        status: SuggestedUpdateStatus,
        actor: Actor,
        reason: str | None = None,
    ) -> SuggestedUpdateDTO:
        if status not in SUGGESTED_UPDATE_STATUSES:
            raise SuggestedUpdateInvalidError("invalid suggested update status")
        suggested_update = self._suggested_updates.lock(project_id, suggested_update_id)
        if suggested_update is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        file = self._files.get(project_id, suggested_update.target_file_id)
        if file is None:
            raise SuggestedUpdateNotFoundError(str(suggested_update_id))
        if suggested_update.status == status:
            return SuggestedUpdateDTO.model_validate(suggested_update)
        self._suggested_updates.set_status(
            suggested_update,
            status=status,
            changed_at=_now(),
        )
        self._changes.record(
            project_id,
            actor,
            FileChange(
                file.id,
                file.filename,
                _DECISIONS[status],
                suggestion=suggested_update,
                reason=reason,
            ),
        )
        self._session.commit()
        self._session.refresh(suggested_update)
        return SuggestedUpdateDTO.model_validate(suggested_update)


def _now() -> datetime:
    return datetime.now(timezone.utc)
