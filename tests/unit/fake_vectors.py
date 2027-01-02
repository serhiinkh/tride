"""Stands in for `EmbeddingStateRepository`, whose SQL needs PostgreSQL."""

from engine.vectors import VectorSet


class FakeVectors:
    def __init__(self, size: int = 768) -> None:
        self.used = VectorSet(id=1, model="", size=size, in_columns=True)
        self.saved: dict = {}

    def active(self) -> VectorSet:
        return self.used

    def hold(self, vectors: VectorSet) -> None:
        assert vectors == self.used

    def read(self, kind, vectors, chunk_ids) -> dict:
        return {key: self.saved[key] for key in chunk_ids if key in self.saved}

    def save(self, kind, vectors, by_chunk) -> None:
        self.saved.update(by_chunk)
