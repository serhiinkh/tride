"""Where the vectors of a set are saved, for every query that reads them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ColumnElement, Select, cast, exists, func, literal_column

from engine.models import Chunk, ChunkVector, TicketChunk, TicketChunkVector

ChunkKind = type[Chunk] | type[TicketChunk]
KINDS: tuple[ChunkKind, ...] = (Chunk, TicketChunk)
TABLES: dict[ChunkKind, Any] = {Chunk: ChunkVector, TicketChunk: TicketChunkVector}


@dataclass(frozen=True)
class VectorSet:
    """`model` is empty until the first start of Tride recorded it."""

    id: int
    model: str
    size: int
    provider: str | None = None
    in_columns: bool = False


def with_vectors(
    query: Select, kind: ChunkKind, vectors: VectorSet
) -> tuple[Select, ColumnElement]:
    """The query with only the chunks that have a vector in this set, and the vector."""
    if vectors.in_columns:
        return query.where(kind.embedding.is_not(None)), kind.embedding
    table = TABLES[kind]
    # Written like the index, which PostgreSQL would not use otherwise. The size is part of the
    # text for the same reason.
    column = cast(table.embedding, Vector(vectors.size))
    query = query.join(table, table.chunk_id == kind.id).where(
        table.set_id == vectors.id,
        func.vector_dims(table.embedding) == literal_column(str(int(vectors.size))),
    )
    return query, column


def has_vector(kind: ChunkKind, vectors: VectorSet) -> ColumnElement[bool]:
    if vectors.in_columns:
        return kind.embedding.is_not(None)
    table = TABLES[kind]
    return exists().where(table.chunk_id == kind.id, table.set_id == vectors.id)
