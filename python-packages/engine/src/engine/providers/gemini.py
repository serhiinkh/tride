from functools import cached_property
from typing import Iterator

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)


_RETRY = dict(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)


class GeminiEmbedding:
    """Embedding provider backed by Google Gemini.

    Batches up to 100 inputs per call (Gemini API limit). Retries on transient
    errors with exponential backoff (handles free-tier RPM caps).
    """

    def __init__(self, api_key: str, model: str, dim: int) -> None:
        self.api_key = api_key
        self.model = model
        self.dim = dim

    @cached_property
    def _client(self):
        from google import genai

        return genai.Client(api_key=self.api_key)

    @retry(**_RETRY)
    def _embed_one_batch(self, texts: list[str]) -> list[list[float]]:
        from google.genai import types

        result = self._client.models.embed_content(
            model=self.model,
            contents=texts,
            config=types.EmbedContentConfig(output_dimensionality=self.dim),
        )
        return [e.values for e in result.embeddings]

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):
            out.extend(self._embed_one_batch(texts[i : i + 100]))
        return out


class GeminiLLM:
    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    @cached_property
    def _client(self):
        from google import genai

        return genai.Client(api_key=self.api_key)

    @retry(**_RETRY)
    def generate(self, system: str, user: str) -> str:
        from google.genai import types

        result = self._client.models.generate_content(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(system_instruction=system),
        )
        return result.text or ""

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield text chunks as they arrive from Gemini.

        We deliberately don't wrap iteration in `@retry` — once chunks have
        been yielded to the caller we can't replay the prefix. The initial
        `generate_content_stream` call (which sets up the stream) is cheap and
        fails fast on auth/quota errors; transient failures during iteration
        bubble up and become an `event: error` for the streaming endpoint.
        """
        from google.genai import types

        response = self._client.models.generate_content_stream(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(system_instruction=system),
        )
        for chunk in response:
            if chunk.text:
                yield chunk.text
