from functools import lru_cache

from engine.config import get_settings
from engine.providers.base import EmbeddingProvider, LLMProvider
from engine.providers.gemini import GeminiEmbedding, GeminiLLM
from engine.providers.openai_compat import OpenAICompatEmbedding, OpenAICompatLLM
from engine.secrets import get_secret_provider


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    s = get_settings()
    if s.embedding_provider == "gemini":
        api_key = s.gemini_api_key or get_secret_provider().get("gemini-api-key")
        return GeminiEmbedding(api_key=api_key, model=s.gemini_embed_model, dim=s.embedding_dim)
    if s.embedding_provider == "openai_compat":
        api_key = s.openai_api_key or get_secret_provider().get("openai-api-key")
        return OpenAICompatEmbedding(
            api_key=api_key,
            base_url=s.openai_base_url,
            model=s.openai_embed_model,
            dim=s.embedding_dim,
        )
    raise RuntimeError(f"unknown embedding provider: {s.embedding_provider}")


@lru_cache
def get_llm_provider() -> LLMProvider:
    s = get_settings()
    if s.llm_provider == "gemini":
        api_key = s.gemini_api_key or get_secret_provider().get("gemini-api-key")
        return GeminiLLM(api_key=api_key, model=s.gemini_llm_model)
    if s.llm_provider == "openai_compat":
        api_key = s.openai_api_key or get_secret_provider().get("openai-api-key")
        return OpenAICompatLLM(
            api_key=api_key,
            base_url=s.openai_base_url,
            model=s.openai_llm_model,
        )
    raise RuntimeError(f"unknown LLM provider: {s.llm_provider}")
