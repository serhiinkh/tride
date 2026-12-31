from functools import lru_cache

from api.vectors.base import Hit, TicketHit, VectorStore
from api.vectors.pgvector_store import PgVectorStore


@lru_cache
def get_vector_store() -> VectorStore:
    return PgVectorStore()


__all__ = ["Hit", "TicketHit", "VectorStore", "get_vector_store"]
