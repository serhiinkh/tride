"""How a note on a file reads in search results, for people's agents and for chat."""

from collections.abc import Iterable, Sequence
from uuid import UUID

from engine.models import Chunk, FileNote

MAX_FIELD_CHARS = 1_500


def note_text(note: FileNote, *, filename: str, file_sha256: str) -> str:
    """It names the file and says what it corrects, because it can be read on its own."""
    # Notes go when the file changes. This one was suggested for an earlier version.
    changed = note.file_sha256 != file_sha256
    lines = [
        f"Note added to {filename} on {note.created_at:%Y-%m-%d}. Tride cannot edit this file, "
        "so the note corrects it. "
        + (
            "It was written for an earlier version, so the file may already be right."
            if changed
            else "Where they differ, the note is newer."
        ),
        note.title,
    ]
    if note.old_text:
        lines.append(f"Text in the file: {_clip(note.old_text)}")
    if note.new_text:
        lines.append(f"Correct text: {_clip(note.new_text)}")
    else:
        lines.append("This text no longer applies.")
    if note.reason:
        lines.append(f"Reason: {_clip(note.reason)}")
    return "\n".join(lines)


def with_order(texts: Sequence[str]) -> list[str]:
    """Say which note is the newest. `texts` starts with the newest one.

    Two notes can contradict each other. Without this a reader takes any of them for
    current. It is added when notes are read and never saved, because it changes with
    every new note."""
    total = len(texts)
    if total < 2:
        return list(texts)
    ordered = []
    for number, text in enumerate(texts, start=1):
        order = f"This is note {number} of {total} on this file, " + (
            "the newest. Where notes disagree, this one is current."
            if number == 1
            else "an older one. Where it disagrees with a newer note, the newer note is current."
        )
        first, _, rest = text.partition("\n")
        ordered.append(f"{first}\n{order}\n{rest}")
    return ordered


def ordered_chunk_texts(chunks: Iterable[Chunk]) -> dict[UUID, str]:
    """The text of each note chunk with its place among the notes of its file. `chunks`
    are all notes of the files, in the order they were added."""
    by_store_file: dict[UUID, list[Chunk]] = {}
    for chunk in chunks:
        by_store_file.setdefault(chunk.store_file_id, []).insert(0, chunk)
    return {
        chunk.id: text
        for notes in by_store_file.values()
        for chunk, text in zip(notes, with_order([n.content for n in notes]), strict=True)
    }


def _clip(text: str) -> str:
    return text if len(text) <= MAX_FIELD_CHARS else f"{text[:MAX_FIELD_CHARS].rstrip()}…"
