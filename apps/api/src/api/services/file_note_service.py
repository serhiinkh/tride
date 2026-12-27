"""Notes on files that Tride cannot edit, such as PDFs, images and Drive documents."""

from __future__ import annotations

import logging
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from api.dto import FileNoteDTO
from api.services.file_service import FileNotFoundError
from api.text_patch import changed_text
from engine.file_notes import note_text, with_order
from engine.models import FileNote, SuggestedUpdate
from engine.queues import get_queue
from engine.repositories import FileNoteRepository, FileRepository, ProjectChangeRepository
from engine.services import Actor, ChangeRecorder, FileChange

log = logging.getLogger(__name__)


class FileNoteNotFoundError(LookupError):
    pass


class FileNoteEmptyError(ValueError):
    """The message can be shown to the caller."""


class FileNoteService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._notes = FileNoteRepository(session)
        self._files = FileRepository(session)
        self._people = ProjectChangeRepository(session)
        self._changes = ChangeRecorder(session)

    def stage(self, suggestion: SuggestedUpdate, *, actor: Actor, reason: str | None) -> None:
        """Turn a suggestion into a note without committing. Afterwards call `index`."""
        file = self._files.lock(suggestion.project_id, suggestion.target_file_id)
        if file is None:
            raise FileNotFoundError(str(suggestion.target_file_id))
        old_text, new_text = changed_text(suggestion.patch or "")
        if not old_text and not new_text:
            raise FileNoteEmptyError("this suggestion has no text to add as a note")
        self._notes.add(
            FileNote(
                id=uuid4(),
                project_id=suggestion.project_id,
                file_id=file.id,
                suggested_update_id=suggestion.id,
                file_sha256=suggestion.target_file_sha256,
                title=suggestion.title,
                old_text=old_text,
                new_text=new_text,
                reason=suggestion.reason,
                created_by_user_id=actor.user_id,
            )
        )
        self._changes.record(
            suggestion.project_id,
            actor,
            FileChange(
                file.id, file.filename, "suggestion_noted", suggestion=suggestion, reason=reason
            ),
        )

    def index(self, file_id: UUID) -> None:
        """Bring search in step with the notes. Without it they still show up next to other
        results of the file, so a queue problem must not undo the decision."""
        try:
            get_queue().enqueue("index_file_notes_job", {"file_id": str(file_id)})
        except Exception:  # noqa: BLE001
            log.exception("notes of file %s could not be queued for indexing", file_id)

    def list(self, project_id: UUID, file_id: UUID) -> list[FileNoteDTO]:
        """Newest first."""
        file = self._files.get(project_id, file_id)
        if file is None:
            raise FileNotFoundError(str(file_id))
        return [
            FileNoteDTO(
                id=note.id,
                title=note.title,
                old_text=note.old_text,
                new_text=note.new_text,
                reason=note.reason,
                created_by_name=self._people.user_name(note.created_by_user_id),
                created_at=note.created_at,
                file_changed_since=note.file_sha256 != file.sha256,
            )
            for note in self._notes.list_by_files(project_id, [file_id])
        ]

    def remove(
        self,
        project_id: UUID,
        file_id: UUID,
        note_id: UUID,
        *,
        actor: Actor,
        reason: str | None = None,
    ) -> None:
        file = self._files.lock(project_id, file_id)
        note = self._notes.lock(project_id, file_id, note_id) if file else None
        if file is None or note is None:
            raise FileNoteNotFoundError(str(note_id))
        # Its chunks are deleted with it.
        self._notes.delete(note)
        self._changes.record(
            project_id,
            actor,
            FileChange(
                file.id,
                file.filename,
                "note_removed",
                details={"title": note.title},
                reason=reason,
            ),
        )
        self._session.commit()
        self.index(file_id)

    def texts(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, list[str]]:
        """The notes of many files as agents and chat read them."""
        notes = self._notes.list_by_files(project_id, file_ids)
        files = {
            file.id: file
            for file in self._files.find_many_by_ids(list({note.file_id for note in notes}))
        }
        texts: dict[UUID, list[str]] = {}
        for note in notes:
            file = files[note.file_id]
            texts.setdefault(note.file_id, []).append(
                note_text(note, filename=file.filename, file_sha256=file.sha256)
            )
        return {file_id: with_order(newest_first) for file_id, newest_first in texts.items()}
