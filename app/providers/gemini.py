from functools import cached_property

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
