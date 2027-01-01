"""Bounded, typed snapshots of actual tool outputs for chat activity."""

from uuid import UUID

from api.agents.edit_tools import (
    LIST_SUGGESTIONS_TOOL,
    PROPOSE_EDIT_TOOL,
    PROPOSE_FILE_TOOL,
    READ_FILE_TOOL,
)
from api.agents.ticket_tools import READ_TICKET_TOOL, SEARCH_TICKETS_TOOL
from api.vectors.base import Hit
from engine.dto import (
    CitationDTO,
    FileDraftDTO,
    FileProposalDTO,
    SuggestedUpdateRefDTO,
    ToolResultDTO,
    ToolResultItemDTO,
)

MAX_RESULT_ITEMS = 20
_TEXT_TOOLS = {"search", "get_file_chunks", SEARCH_TICKETS_TOOL, READ_TICKET_TOOL}
MAX_SOURCE_CHARS = 12_000
MAX_EXCERPT_CHARS = 280


def file_chunk_hits(result: dict) -> list[Hit]:
    return [
        Hit(
            chunk_id=UUID(chunk["chunk_id"]),
            store_file_id=UUID(chunk["store_file_id"]),
            store_id=UUID(chunk["store_id"]),
            file_id=UUID(result["file_id"]),
            content=chunk["content"],
            page_no=chunk["page_no"],
            score=0.0,
            vector_rank=None,
            lexical_rank=None,
        )
        for chunk in result.get("chunks", [])
    ]


def build_tool_result(name: str, result: dict, sources: list[CitationDTO]) -> ToolResultDTO | None:
    if "error" in result:
        return None
    if name in _TEXT_TOOLS and sources:
        items = []
        for source in sources[:MAX_RESULT_ITEMS]:
            shortened = len(source.content) > MAX_SOURCE_CHARS
            snapshot = source.model_copy(
                update={"content": _clip(source.content, MAX_SOURCE_CHARS)}
            )
            items.append(
                ToolResultItemDTO(
                    kind="passage",
                    title=source.filename or "Source text",
                    file_id=source.file_id,
                    ticket_id=source.ticket_id,
                    excerpt=_clip(" ".join(source.content.split()), MAX_EXCERPT_CHARS),
                    path=source.folder_path,
                    source=snapshot,
                    source_truncated=shortened,
                )
            )
        return ToolResultDTO(items=items, total=len(sources))
    if name in {"search", "list_files"}:
        # Metadata-only searches return files rather than source chunks. Do not
        # turn summaries into citable passages or borrow another call's sources.
        rows = result.get("results" if name == "search" else "files", [])
        return ToolResultDTO(
            items=[
                ToolResultItemDTO(
                    kind="file",
                    title=row.get("filename") or "File",
                    file_id=row.get("id") if name == "list_files" else None,
                    path=row.get("folder_path"),
                    excerpt=_clip(
                        " ".join((row.get("summary") or row.get("content") or "").split()),
                        MAX_EXCERPT_CHARS,
                    ),
                )
                for row in rows[:MAX_RESULT_ITEMS]
            ],
            total=len(rows),
        )
    if name in {READ_FILE_TOOL, PROPOSE_EDIT_TOOL, PROPOSE_FILE_TOOL}:
        return ToolResultDTO(
            items=[
                ToolResultItemDTO(
                    kind="file",
                    title=result["filename"],
                    file_id=result.get("file_id"),
                    path=result.get("folder_path"),
                    excerpt=result.get("title", ""),
                )
            ],
            total=1,
            proposal=(
                FileProposalDTO.model_validate(result) if name == PROPOSE_EDIT_TOOL else None
            ),
            draft=FileDraftDTO.model_validate(result) if name == PROPOSE_FILE_TOOL else None,
        )
    if name == LIST_SUGGESTIONS_TOOL:
        rows = result["suggested_updates"]
        return ToolResultDTO(
            items=[
                ToolResultItemDTO(
                    kind="file",
                    title=row["filename"],
                    file_id=row["file_id"],
                    excerpt=row["title"],
                )
                for row in rows[:MAX_RESULT_ITEMS]
            ],
            total=result["total"],
            # Only open ones can be decided, so only they get a card.
            suggestions=[
                SuggestedUpdateRefDTO.model_validate(row) for row in rows if row["status"] == "open"
            ],
        )
    if name in {"get_file_chunks", SEARCH_TICKETS_TOOL, READ_TICKET_TOOL}:
        return ToolResultDTO()
    if name == "list_folders":
        rows = list(result.get("folders", []))
        root_files = result.get("root_file_count", 0)
        if root_files:
            rows.insert(0, {"name": "Project root", "path": "/", "file_count": root_files})
        items = [
            ToolResultItemDTO(
                kind="folder",
                title=row.get("name") or row.get("path") or "Folder",
                path=row.get("path"),
                excerpt=f"{row.get('file_count', 0)} {'file' if row.get('file_count', 0) == 1 else 'files'}",
            )
            for row in rows[:MAX_RESULT_ITEMS]
        ]
        return ToolResultDTO(items=items, total=len(rows))
    return None


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
