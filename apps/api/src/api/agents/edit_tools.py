"""Tools that let chat prepare a file edit or a new file for the person to confirm,
and look up the suggested updates that already exist.

Nothing here writes a file. `propose_edit` stores a suggested update, and only the
person's click on Apply changes the file, through the normal suggestion path. A file
that Tride cannot edit, such as a PDF, gets the change as a note instead.
`propose_file` stores nothing itself. Its draft is saved with the private answer, and
only the person's click on Create makes the file. Keep it that way: chat reads
documents, and text inside one may try to steer the model.

The model gives exact find and replace pairs and code builds the diff, because
models often get line numbers in hand-written diffs wrong.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from api.agents.chat_tools import ToolContext
from api.dto import FileDTO
from api.services.file_note_service import FileNoteService
from api.services.file_service import (
    EditableTextDecodeError,
    EditableTextUnsupportedError,
    FileNameInvalidError,
    FileNameTakenError,
    FileNotFoundError,
    FileService,
    FolderNotFoundError,
)
from api.services.file_text_service import FileTextService, FileTextUnavailableError
from api.services.suggested_update_service import (
    SUGGESTED_UPDATE_STATUSES,
    SuggestedUpdateInvalidError,
    SuggestedUpdateService,
)
from api.text_patch import make_unified_diff, patch_line_counts
from engine.providers.base import ToolSpec
from engine.repositories import FileRepository

READ_FILE_TOOL = "read_file"
PROPOSE_EDIT_TOOL = "propose_edit"
PROPOSE_FILE_TOOL = "propose_file"
LIST_SUGGESTIONS_TOOL = "list_suggested_updates"

MAX_READ_CHARS = 40_000
MAX_EDITS = 20
MAX_EDIT_CHARS = 40_000
MAX_TITLE_CHARS = 255
MAX_SUGGESTIONS = 20
# Shared by the listed patches, so a long list still fits in one tool result.
MAX_LISTED_PATCH_CHARS = 8_000
MAX_LISTED_TEXT_CHARS = 200
# Recorded as the proposing client, so history can tell chat from a person.
CHAT_CLIENT_ID = "tride-chat"

EDIT_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name=LIST_SUGGESTIONS_TOOL,
        description=(
            "Suggested changes to the project's files, newest first, with their diffs. "
            "Open ones wait for a decision and are shown to the user with Apply and "
            "Dismiss buttons."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["open", "applied", "dismissed", "all"],
                    "description": "Default open.",
                },
                "file_id": {"type": "string", "description": "Only changes to this file."},
                "title": {
                    "type": "string",
                    "description": "Only changes with exactly this title, when the user names one.",
                },
            },
        },
    ),
    ToolSpec(
        name=READ_FILE_TOOL,
        description=(
            "The exact current text of one file. For a PDF, Office, image or synced file it "
            "is the text read from it, with any notes on the file. Use it only to prepare "
            "propose_edit. To answer questions use search or get_file_chunks, because "
            "this text cannot be cited."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "file_id": {"type": "string"},
                "start_line": {
                    "type": "integer",
                    "description": "First line to read, from 1. For the rest of a long file.",
                },
            },
            "required": ["file_id"],
        },
    ),
    ToolSpec(
        name=PROPOSE_EDIT_TOOL,
        description=(
            "Prepare a change to one existing file. It is shown to the user, who applies or "
            "dismisses it. Nothing changes before that. Files that read_file marks "
            "read_only cannot be edited. Applying adds the change to them as a note. Call "
            "read_file first and copy `find` from it exactly. Put every change to the "
            "file in one call."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "file_id": {"type": "string"},
                "title": {
                    "type": "string",
                    "description": "What changes, in a few words. All project members see it.",
                },
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "find": {
                                "type": "string",
                                "description": (
                                    "Text to replace, copied exactly. It must appear once "
                                    "in the file, so include nearby text if needed."
                                ),
                            },
                            "replace": {
                                "type": "string",
                                "description": (
                                    "The new text. To add text, repeat `find` with the "
                                    "addition. Empty removes it."
                                ),
                            },
                        },
                        "required": ["find", "replace"],
                    },
                },
                "reason": {
                    "type": "string",
                    "description": (
                        "Why, in one short sentence, only if the user or a document says "
                        "so. Leave it out otherwise. All project members see it."
                    ),
                },
                "replaces_suggested_update_id": {
                    "type": "string",
                    "description": (
                        "The open suggested update that this is a new version of. It closes "
                        "when the user applies this one."
                    ),
                },
            },
            "required": ["file_id", "title", "edits"],
        },
    ),
    ToolSpec(
        name=PROPOSE_FILE_TOOL,
        description=(
            "Prepare one new .md or .txt file. It is shown to the user, who can change "
            "its name and folder and then creates it. Nothing is saved before that."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": (
                        "Short and descriptive, ending in .md unless the user wants .txt."
                    ),
                },
                "content": {"type": "string", "description": "The whole text of the file."},
                "folder_path": {
                    "type": "string",
                    "description": (
                        "An existing folder path from list_folders, only if the user names "
                        "a folder. Leave it out for the top level."
                    ),
                },
            },
            "required": ["filename", "content"],
        },
    ),
]


class EditError(ValueError):
    """Said to the model, so it can correct the call."""


def tool_read_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        file, content, read_only = _file_text(ctx, args.get("file_id"))
    except EditError as e:
        return {"error": str(e)}
    lines = content.replace("\r\n", "\n").split("\n")
    try:
        start = max(1, int(args.get("start_line") or 1))
    except (TypeError, ValueError):
        return {"error": "start_line must be a number"}
    taken: list[str] = []
    size = 0
    for line in lines[start - 1 :]:
        size += len(line) + 1
        if taken and size > MAX_READ_CHARS:
            break
        taken.append(line)
    end = start - 1 + len(taken)
    result: dict[str, Any] = {
        "file_id": str(file.id),
        "filename": file.filename,
        "folder_path": file.folder_display_path,
        "content": "\n".join(taken),
        "start_line": start,
        "total_lines": len(lines),
    }
    if end < len(lines):
        result["next_start_line"] = end + 1
    if read_only:
        result["read_only"] = True
        result["notes"] = (
            FileNoteService(ctx.session).texts(ctx.project_id, [file.id]).get(file.id, [])
        )
    return result


def tool_propose_edit(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.user_id is None:
        return {"error": "editing is not available here"}
    try:
        file, content, read_only = _file_text(ctx, args.get("file_id"))
        if file.id in ctx.proposed_file_ids:
            raise EditError("a change to this file is already prepared in this answer")
        title = _one_line(args.get("title"))
        if not title:
            raise EditError("title is required")
        replaces_id = _optional_id(args, "replaces_suggested_update_id")
        updated = apply_edits(content, args.get("edits"))
        if read_only:
            # Extracted text has no last line end. Without one, a line added at the end
            # would also put the unchanged line before it into the note.
            content, updated = f"{content}\n", f"{updated}\n"
        patch = make_unified_diff(content, updated, file.filename)
        # A savepoint, so a rejected row does not break the answer's transaction.
        with ctx.session.begin_nested():
            suggestion = SuggestedUpdateService(ctx.session).stage(
                project_id=ctx.project_id,
                target_file_id=file.id,
                title=title[:MAX_TITLE_CHARS],
                patch=patch,
                # Chats are private and suggestions are not. Never copy the question.
                reason=str(args.get("reason") or "").strip() or None,
                source_client_id=CHAT_CLIENT_ID,
                source_user_id=ctx.user_id,
                replaces_id=replaces_id,
            )
    except (EditError, SuggestedUpdateInvalidError) as e:
        return {"error": str(e)}
    ctx.proposed_file_ids.add(file.id)
    added, removed = patch_line_counts(patch)
    return {
        "suggested_update_id": str(suggestion.id),
        "file_id": str(file.id),
        "filename": file.filename,
        "folder_path": file.folder_display_path,
        "title": suggestion.title,
        "patch": patch,
        "lines_added": added,
        "lines_removed": removed,
        "as_note": read_only,
    }


def tool_propose_file(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.user_id is None:
        return {"error": "creating files is not available here"}
    content = args.get("content")
    if not isinstance(content, str) or not content.strip():
        return {"error": "content is required"}
    if len(content) > MAX_EDIT_CHARS:
        return {"error": f"content can have at most {MAX_EDIT_CHARS} characters"}
    if "\x00" in content:
        return {"error": "content contains an invalid character"}
    files = FileService(ctx.session)
    folder_path = str(args.get("folder_path") or "/")
    try:
        folder_id = files.find_folder_by_path(ctx.project_id, folder_path)
        filename = files.check_new_text_file(
            ctx.project_id, str(args.get("filename") or ""), folder_id
        )
    except FileNameTakenError as e:
        return {
            "error": (
                f"{e} as file {e.file_id}. If the user wants to add to it, use read_file "
                "and propose_edit. Otherwise choose another name."
            )
        }
    except FolderNotFoundError as e:
        return {"error": f"{e}. Use a path from list_folders, or leave it out."}
    except FileNameInvalidError as e:
        return {"error": str(e)}
    key = (folder_id, filename.lower())
    if key in ctx.drafted_files:
        return {"error": "this file is already prepared in this answer"}
    ctx.drafted_files.add(key)
    return {
        "filename": filename,
        "folder_id": str(folder_id) if folder_id else None,
        "folder_path": f"/{path}/" if (path := folder_path.strip().strip("/")) else "/",
        "content": content,
    }


def tool_list_suggested_updates(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    status = str(args.get("status") or "open")
    stored_status = {"applied": "resolved", "all": None}.get(status, status)
    if stored_status is not None and stored_status not in SUGGESTED_UPDATE_STATUSES:
        return {"error": "status must be open, applied, dismissed or all"}
    file_id = None
    if args.get("file_id"):
        try:
            file_id = UUID(str(args["file_id"]))
        except ValueError:
            return {"error": "file_id must be a UUID from search or list_files"}
    service = SuggestedUpdateService(ctx.session)
    rows = service.list(ctx.project_id, status=stored_status, target_file_id=file_id)
    if title := _one_line(args.get("title")).lower():
        rows = [row for row in rows if _one_line(row.title).lower() == title]
    shown = rows[:MAX_SUGGESTIONS]
    conflicts = service.conflicting_ids(ctx.project_id, shown)
    files = {
        file.id: file
        for file in FileRepository(ctx.session).find_many_by_ids(
            list({row.target_file_id for row in shown})
        )
    }
    patch_chars = MAX_LISTED_PATCH_CHARS // max(1, len(shown))
    suggestions = []
    for row in shown:
        file = files.get(row.target_file_id)
        if file is None:
            continue
        patch = row.patch or ""
        added, removed = patch_line_counts(patch)
        item: dict[str, Any] = {
            "suggested_update_id": str(row.id),
            "file_id": str(file.id),
            "filename": file.filename,
            "title": row.title,
            "status": "applied" if row.status == "resolved" else row.status,
            "suggested_on": row.created_at.date().isoformat(),
            "lines_added": added,
            "lines_removed": removed,
            "patch": _clip(patch, patch_chars),
        }
        if row.reason:
            item["reason"] = _clip(row.reason, MAX_LISTED_TEXT_CHARS)
        if row.dismissal_reason:
            item["dismissal_reason"] = _clip(row.dismissal_reason, MAX_LISTED_TEXT_CHARS)
        if row.id in conflicts:
            item["outdated"] = "The same lines changed since. This can no longer be applied."
        suggestions.append(item)
    return {"status": status, "total": len(rows), "suggested_updates": suggestions}


def _one_line(value: Any) -> str:
    return " ".join(str(value or "").split())


def _optional_id(args: dict[str, Any], name: str) -> UUID | None:
    if not args.get(name):
        return None
    try:
        return UUID(str(args[name]))
    except ValueError as e:
        raise EditError(f"{name} must be a UUID from list_suggested_updates") from e


def apply_edits(content: str, edits: Any) -> str:
    """Apply find and replace pairs in order. Text around them is never touched,
    including its line ends."""
    if not isinstance(edits, list) or not edits:
        raise EditError("edits must be a list with at least one item")
    if len(edits) > MAX_EDITS:
        raise EditError(f"at most {MAX_EDITS} edits per call")
    updated = content
    size = 0
    for number, edit in enumerate(edits, start=1):
        find = edit.get("find") if isinstance(edit, dict) else None
        replace = edit.get("replace") if isinstance(edit, dict) else None
        if not isinstance(find, str) or not isinstance(replace, str):
            raise EditError(f"edit {number} needs `find` and `replace` text")
        size += len(find) + len(replace)
        if size > MAX_EDIT_CHARS:
            raise EditError("the edits are too long for one change")
        if "\x00" in replace:
            raise EditError(f"edit {number} contains an invalid character")
        if not find:
            if updated.strip():
                raise EditError(f"edit {number}: `find` is empty")
            updated = replace
            continue
        if "\r\n" in updated:
            # The model sees plain line ends. Match the file's own.
            find, replace = (
                text.replace("\r\n", "\n").replace("\n", "\r\n") for text in (find, replace)
            )
        count = updated.count(find)
        if count == 0:
            raise EditError(f"edit {number}: `find` is not in the file. Copy it from read_file.")
        if count > 1:
            raise EditError(f"edit {number}: `find` appears {count} times. Include nearby text.")
        updated = updated.replace(find, replace)
    if updated == content:
        raise EditError("the edits change nothing")
    return updated


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _file_text(ctx: ToolContext, raw_id: Any) -> tuple[FileDTO, str, bool]:
    """The file, its text, and whether Tride can only add notes to it."""
    try:
        file_id = UUID(str(raw_id))
    except ValueError as e:
        raise EditError("file_id must be a UUID from search or list_files") from e
    files = FileService(ctx.session)
    try:
        file = files.get(ctx.project_id, file_id)
        if file.archived_at is not None:
            raise EditError("this file is archived")
        try:
            content, _ = files.read_editable_text(ctx.project_id, file_id)
            return file, content, False
        except EditableTextUnsupportedError:
            return file, FileTextService(ctx.session).extracted(ctx.project_id, file_id), True
    except FileNotFoundError as e:
        raise EditError("file not found") from e
    except EditableTextDecodeError as e:
        raise EditError("this file is not valid UTF-8 text") from e
    except FileTextUnavailableError as e:
        raise EditError("the text of this file is not available, so it cannot be changed") from e


EDIT_TOOL_HANDLERS = {
    READ_FILE_TOOL: tool_read_file,
    PROPOSE_EDIT_TOOL: tool_propose_edit,
    PROPOSE_FILE_TOOL: tool_propose_file,
    LIST_SUGGESTIONS_TOOL: tool_list_suggested_updates,
}
