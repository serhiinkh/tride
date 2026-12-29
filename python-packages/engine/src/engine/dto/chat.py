from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CitationCheckDTO(BaseModel):
    """Whether the cited passages support one claim. `marker` counts the answer's groups
    of `[N]` from 0. `quote` is the supporting sentence, copied from this passage."""

    marker: int
    supported: bool
    quote: str | None = None


class CitationDTO(BaseModel):
    """A snapshot of one chunk the LLM was shown when generating an
    assistant message. Stored denormalized on the message so the citation
    survives even if the source chunk is later edited or re-ingested."""

    chunk_id: UUID
    file_id: UUID
    store_file_id: UUID
    filename: str
    folder_path: str = "/"
    page_no: int | None
    # From `describe_dates`, as they were when the answer was written.
    dates: str | None = None
    content: str
    score: float
    # None until the answer was checked.
    checks: list[CitationCheckDTO] | None = None

    @property
    def heading(self) -> str:
        """How prompts introduce this passage."""
        page = f" p.{self.page_no}" if self.page_no is not None else ""
        return f"{self.filename}{page}{f' ({self.dates})' if self.dates else ''}"


class ToolResultItemDTO(BaseModel):
    kind: Literal["passage", "file", "folder"]
    title: str
    # Not saved before Drive files had their own access rule.
    file_id: UUID | None = None
    excerpt: str = ""
    path: str | None = None
    source: CitationDTO | None = None
    source_truncated: bool = False


class SuggestedUpdateRefDTO(BaseModel):
    """A suggested update shown in an answer. Read its state from the suggested update."""

    suggested_update_id: UUID
    file_id: UUID
    filename: str
    title: str
    lines_added: int
    lines_removed: int


class FileProposalDTO(SuggestedUpdateRefDTO):
    """A file change prepared in this answer."""

    patch: str
    # The file cannot be edited, so applying adds a note.
    as_note: bool = False


class FileDraftDTO(BaseModel):
    """A new file prepared in this answer. It exists only here until the person
    creates it, which sets `created_file_id`."""

    filename: str
    folder_id: UUID | None = None
    folder_path: str = "/"
    content: str
    created_file_id: UUID | None = None


class ToolResultDTO(BaseModel):
    items: list[ToolResultItemDTO] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    proposal: FileProposalDTO | None = None
    draft: FileDraftDTO | None = None
    suggestions: list[SuggestedUpdateRefDTO] = Field(default_factory=list)


class ToolEventDTO(BaseModel):
    """Replay record of one tool call the chat agent made while
    producing an assistant message. Persisted on the assistant message
    so the UI's tool-call strip survives a page reload."""

    id: str
    name: str
    arguments: dict[str, Any] = {}
    summary: str
    result: ToolResultDTO | None = None


class ChatMessageDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chat_id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["completed", "stopped"] = "completed"
    citations: list[CitationDTO] | None = None
    tool_events: list[ToolEventDTO] | None = None
    created_at: datetime


class ChatDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
