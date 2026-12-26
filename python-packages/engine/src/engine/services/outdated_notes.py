"""Remove the notes of a file whose content changed."""

from __future__ import annotations

from engine.models import File
from engine.repositories import FileNoteRepository
from engine.services.change_recorder import FileChange


def remove_outdated_notes(notes: FileNoteRepository, file: File) -> list[FileChange]:
    """Nobody can be sure that a note still applies to the new content. If it does, a new
    suggestion can bring it back. Returns what to record, without committing.

    Their chunks are deleted with them."""
    removed = notes.list_by_files(file.project_id, [file.id])
    for note in removed:
        notes.delete(note)
    return [
        FileChange(
            file.id,
            file.filename,
            "note_removed",
            details={"title": note.title, "file_changed": True},
        )
        for note in removed
    ]
