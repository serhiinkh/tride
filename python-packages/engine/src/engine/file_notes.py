"""How a note on a file reads in search results, for people's agents and for chat."""

from engine.models import FileNote

MAX_FIELD_CHARS = 1_500


def note_text(note: FileNote, *, filename: str, file_sha256: str) -> str:
    """It names the file and says what it corrects, because it can be read on its own."""
    lines = [
        f"Note added to {filename} on {note.created_at:%Y-%m-%d}. Tride cannot edit this file, "
        "so the note corrects it. Where they differ, the note is newer.",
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
    if note.file_sha256 != file_sha256:
        lines.append(
            "The file changed after this note was suggested, so the file may already be right."
        )
    return "\n".join(lines)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_FIELD_CHARS else f"{text[:MAX_FIELD_CHARS].rstrip()}…"
