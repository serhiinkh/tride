from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


# --- Auth (browser sessions) ---


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: UUID
    email: EmailStr
    name: str | None
    is_admin: bool
    created_at: datetime


# --- Projects ---


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None


class ProjectOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    created_by_user_id: UUID
    created_at: datetime
    your_role: str | None = None  # populated for routes that know the requester's role


# --- Members ---


class MemberInvite(BaseModel):
    email: EmailStr
    role: str = Field(default="member", pattern="^(owner|member)$")


class MemberOut(BaseModel):
    project_id: UUID
    user_id: UUID
    email: EmailStr
    name: str | None
    role: str
    added_at: datetime


# --- Files (attachments embedded inline) ---


class ChunkingStrategy(BaseModel):
    type: str = "auto"
    max_tokens: int | None = None
    merge_peers: bool = True


class AttachmentOut(BaseModel):
    id: UUID
    store_id: UUID
    status: str
    attributes: dict[str, Any]
    chunking_strategy: dict[str, Any]
    pending_chunk_count: int | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None


class FileOut(BaseModel):
    id: UUID
    project_id: UUID
    filename: str
    mime_type: str
    byte_size: int
    sha256: str
    created_at: datetime
    attachments: list[AttachmentOut]


class FileAttributesUpdate(BaseModel):
    attributes: dict[str, Any]


# --- Search / Query ---


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=100)
    score_threshold: float = 0.0
    filter: dict[str, Any] | None = None


class HitOut(BaseModel):
    chunk_id: UUID
    store_file_id: UUID
    store_id: UUID
    file_id: UUID
    content: str
    page_no: int | None
    score: float
    vector_rank: int | None
    lexical_rank: int | None


class SearchResponse(BaseModel):
    hits: list[HitOut]


class PromptDebug(BaseModel):
    system: str
    user: str


class QueryRequest(BaseModel):
    query: str
    hits: list[HitOut]
    include_prompt: bool = False


class QueryResponse(BaseModel):
    answer: str
    prompt: PromptDebug | None = None


# --- Chunk preview ---


class ChunkOut(BaseModel):
    id: UUID
    store_file_id: UUID
    store_id: UUID
    file_id: UUID
    ordinal: int
    page_no: int | None
    content: str
