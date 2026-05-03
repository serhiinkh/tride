from typing import Iterator, Protocol


class EmbeddingProvider(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LLMProvider(Protocol):
    def generate(self, system: str, user: str) -> str: ...

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield partial text chunks as they arrive from the model.

        Concatenating all yielded chunks should equal what `generate()` would
        return. Used by the chat-streaming path; block-and-show callers stick
        with `generate()`.
        """
        ...
