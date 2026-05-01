from functools import lru_cache

from app.vectors.base import Hit, VectorStore
from app.vectors.pgvector_store import PgVectorStore


@lru_cache
def get_vector_store() -> VectorStore:
    return PgVectorStore()


__all__ = ["Hit", "VectorStore", "get_vector_store"]
