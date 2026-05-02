from typing import Protocol


class EmbeddingProvider(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LLMProvider(Protocol):
    def generate(self, system: str, user: str) -> str: ...
