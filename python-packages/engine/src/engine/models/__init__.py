"""ORM models for the RAG engine.

Importing from `engine.models` (or `engine.models.<aggregate>`) registers
each table on `Base.metadata`. Alembic's env.py imports this package so every
model participates in autogeneration.
"""

from engine.models.api_key import ApiKey
from engine.models.base import Base
from engine.models.chunk import Chunk
from engine.models.file import File
from engine.models.vector_store import VectorStore
from engine.models.vector_store_file import VectorStoreFile, VsfStatus
from engine.models.workspace import Workspace

__all__ = [
    "ApiKey",
    "Base",
    "Chunk",
    "File",
    "VectorStore",
    "VectorStoreFile",
    "VsfStatus",
    "Workspace",
]
