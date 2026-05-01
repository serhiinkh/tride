from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


# --- Files ---

class FileOut(BaseModel):
    id: UUID
    filename: str
    mime_type: str
    byte_size: int
    sha256: str
    created_at: datetime


# --- Vector Stores ---

class VectorStoreCreate(BaseModel):
    name: str
    description: str | None = None


class VectorStoreOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    embedding_dim: int
    created_at: datetime


# --- Vector Store Files (attachments) ---

class ChunkingStrategy(BaseModel):
    type: str = "auto"
    max_tokens: int | None = None
    merge_peers: bool = True


class VectorStoreFileCreate(BaseModel):
    file_id: UUID
    attributes: dict[str, Any] = Field(default_factory=dict)
    chunking_strategy: ChunkingStrategy = Field(default_factory=ChunkingStrategy)


class VectorStoreFileBatchCreate(BaseModel):
    items: list[VectorStoreFileCreate]


class VectorStoreFileAttributesUpdate(BaseModel):
    attributes: dict[str, Any]


class VectorStoreFileOut(BaseModel):
    id: UUID
    vector_store_id: UUID
    file_id: UUID
    status: str
    attributes: dict[str, Any]
    chunking_strategy: dict[str, Any]
    pending_chunk_count: int | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None


# --- Search / Query ---

class SearchRequest(BaseModel):
    vector_store_ids: list[UUID]
    query: str
    top_k: int = 5
    score_threshold: float = 0.0
    filter: dict[str, Any] | None = None


class HitOut(BaseModel):
    chunk_id: UUID
    vector_store_file_id: UUID
    vector_store_id: UUID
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


# --- Chunks (read-only preview of parsed content) ---


class ChunkOut(BaseModel):
    id: UUID
    vector_store_file_id: UUID
    vector_store_id: UUID
    file_id: UUID
    ordinal: int
    page_no: int | None
    content: str
