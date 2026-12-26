"""Read a project's change history, and restore a saved version of a file."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import (
    ProjectChangeContentDTO,
    ProjectChangeDTO,
    ProjectChangePageDTO,
    ProjectChangesSinceDTO,
)
from api.services.file_service import EditableTextDecodeError, FileService
from engine.models import ProjectChange
from engine.repositories import ProjectChangeRepository
from engine.services import Actor
from engine.storage import get_file_storage


class ProjectChangeNotFoundError(LookupError):
    """The change does not exist in this project, or has no saved content."""


class ProjectChangeService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._changes = ProjectChangeRepository(session)
        self._storage = get_file_storage()

    def list(
        self,
        project_id: UUID,
        *,
        limit: int,
        file_id: UUID | None = None,
        before_number: int | None = None,
        decisions_only: bool = False,
    ) -> ProjectChangePageDTO:
        rows = self._changes.list_recent(
            project_id,
            limit=limit + 1,
            file_id=file_id,
            before_number=before_number,
            decisions_only=decisions_only,
        )
        page = rows[:limit]
        return ProjectChangePageDTO(
            changes=[ProjectChangeDTO.model_validate(row) for row in page],
            next_before_number=page[-1].number if len(rows) > limit else None,
        )

    def since(
        self,
        project_id: UUID,
        *,
        since_number: int | None,
        limit: int,
        file_id: UUID | None = None,
    ) -> ProjectChangesSinceDTO:
        """Changes after `since_number`, oldest first. Without it, the newest ones.

        The returned number covers everything up to it, so a caller that passes it
        back never misses a change, even when filtering by file."""
        # Read first: a change committed after this belongs to the next call.
        latest = self._changes.latest_number(project_id)
        if since_number is None:
            rows = self._changes.list_recent(
                project_id, limit=limit, file_id=file_id, before_number=latest + 1
            )[::-1]
            has_more = False
        else:
            rows = self._changes.list_between(
                project_id,
                after_number=since_number,
                up_to_number=latest,
                limit=limit + 1,
                file_id=file_id,
            )
            has_more = len(rows) > limit
            rows = rows[:limit]
        return ProjectChangesSinceDTO(
            # A baseline saves content that was already there. Nothing changed.
            changes=[
                ProjectChangeDTO.model_validate(row) for row in rows if row.action != "baseline"
            ],
            next_since_number=rows[-1].number if has_more else latest,
            has_more=has_more,
        )

    def content(self, project_id: UUID, number: int) -> ProjectChangeContentDTO:
        """The text before and after a change."""
        change = self._get(project_id, number)
        previous = self._changes.previous_version(change)
        return ProjectChangeContentDTO(
            before=self._read(previous) if previous is not None else None,
            after=self._read(change),
            before_missing=previous is None and change.before_sha256 is not None,
        )

    def text_with_hash(self, project_id: UUID, file_id: UUID, sha256: str) -> str | None:
        """An earlier text of a file, if history saved it."""
        change = self._changes.version_with_hash(project_id, file_id, sha256)
        if change is None:
            return None
        try:
            return self._read(change)
        except ProjectChangeNotFoundError:
            return None

    def restore(
        self,
        *,
        project_id: UUID,
        number: int,
        expected_sha256: str,
        actor: Actor,
        reason: str | None = None,
    ) -> tuple[str, str]:
        """Save a change's content as the file's newest version. This is a normal
        edit with the same conflict check, so nothing is removed from history.
        Returns the text and its hash."""
        change = self._get(project_id, number)
        content = self._read(change)
        file = FileService(self._session).update_editable_text(
            project_id=project_id,
            file_id=change.file_id,
            content=content,
            expected_sha256=expected_sha256,
            actor=actor,
            reason=reason,
            restored_from=change.number,
        )
        return content, file.sha256

    def _get(self, project_id: UUID, number: int) -> ProjectChange:
        change = self._changes.get(project_id, number)
        if change is None or change.version_key is None:
            raise ProjectChangeNotFoundError(str(number))
        return change

    def _read(self, change: ProjectChange) -> str:
        try:
            return self._storage.get(change.version_key or "").decode("utf-8")
        except FileNotFoundError as e:
            raise ProjectChangeNotFoundError(str(change.number)) from e
        except UnicodeDecodeError as e:
            raise EditableTextDecodeError(change.filename) from e
