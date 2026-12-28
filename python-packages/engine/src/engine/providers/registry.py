from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from engine.config import get_settings
from engine.db import get_sessionmaker
from engine.providers.base import EmbeddingProvider, LLMProvider
from engine.repositories import EmbeddingStateRepository

if TYPE_CHECKING:
    from engine.providers.gemini import GeminiAuthMode


def resolve_gemini_auth() -> tuple[GeminiAuthMode, str]:
    """Return Gemini auth mode and API key.

    `GEMINI_API_KEY` is the explicit local/API-key path. When no key is
    configured and a Vertex/GCP project is present, service-account auth is
    used through Vertex AI.
    """
    s = get_settings()
    if s.gemini_api_key:
        return "api_key", s.gemini_api_key
    return "vertex_ai", ""


def _vertex_llm_location() -> str:
    """Where Vertex AI runs the language model. "eu" and "us" keep the processing
    there. "global" can process a request in any country."""
    s = get_settings()
    if s.vertex_ai_llm_location:
        return s.vertex_ai_llm_location
    area = s.vertex_ai_location.split("-")[0]
    return {"europe": "eu", "eu": "eu", "us": "us"}.get(area, "global")


def _embedding_dim() -> int:
    """The size the database stores, unless EMBEDDING_DIM says it. The startup
    check makes sure that both agree."""
    configured = get_settings().embedding_dim
    if configured is not None:
        return configured
    with get_sessionmaker()() as session:
        stored = EmbeddingStateRepository(session).vector_size()
    if stored is None:
        raise RuntimeError("The database has no tables yet. Run the database migrations.")
    return stored


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    s = get_settings()
    if s.llm_gateway:
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatEmbedding

        return OpenAICompatEmbedding(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_embedding_model,
            dim=_embedding_dim(),
            gateway=True,
        )
    if s.embedding_provider == "gemini":
        # lazy: slow to load, and most requests need no model
        from engine.providers.gemini import GeminiEmbedding

        auth_mode, api_key = resolve_gemini_auth()
        return GeminiEmbedding(
            api_key=api_key,
            model=s.gemini_embed_model,
            dim=_embedding_dim(),
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    if s.embedding_provider == "openai_compat":
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatEmbedding

        # Prefer per-role override; fall back to the shared openai_*
        # defaults so single-endpoint deployments (Ollama, OpenAI Inc.)
        # don't have to set the long names.
        base_url = s.openai_embed_base_url or s.openai_base_url
        api_key = s.openai_embed_api_key or s.openai_api_key
        return OpenAICompatEmbedding(
            api_key=api_key,
            base_url=base_url,
            model=s.openai_embed_model,
            dim=_embedding_dim(),
            auth_mode=s.openai_embed_auth_mode,
        )
    raise RuntimeError(f"unknown embedding provider: {s.embedding_provider}")


@lru_cache
def get_llm_provider() -> LLMProvider:
    s = get_settings()
    if s.llm_gateway:
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatLLM

        return OpenAICompatLLM(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_chat_model,
            gateway=True,
        )
    if s.llm_provider == "gemini":
        # lazy: slow to load, and most requests need no model
        from engine.providers.gemini import GeminiLLM

        auth_mode, api_key = resolve_gemini_auth()
        return GeminiLLM(
            api_key=api_key,
            model=s.gemini_llm_model,
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=_vertex_llm_location(),
        )
    if s.llm_provider == "openai_compat":
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatLLM

        base_url = s.openai_llm_base_url or s.openai_base_url
        api_key = s.openai_llm_api_key or s.openai_api_key
        return OpenAICompatLLM(
            api_key=api_key,
            base_url=base_url,
            model=s.openai_llm_model,
            auth_mode=s.openai_llm_auth_mode,
        )
    raise RuntimeError(f"unknown LLM provider: {s.llm_provider}")
