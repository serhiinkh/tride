from functools import lru_cache

from engine.config import get_settings
from engine.providers.base import EmbeddingProvider, LLMProvider
from engine.providers.gemini import GeminiAuthMode, GeminiEmbedding, GeminiLLM
from engine.providers.openai_compat import OpenAICompatEmbedding, OpenAICompatLLM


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


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    s = get_settings()
    if s.llm_gateway:
        return OpenAICompatEmbedding(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_embedding_model,
            dim=s.embedding_dim,
            gateway=True,
        )
    if s.embedding_provider == "gemini":
        auth_mode, api_key = resolve_gemini_auth()
        return GeminiEmbedding(
            api_key=api_key,
            model=s.gemini_embed_model,
            dim=s.embedding_dim,
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    if s.embedding_provider == "openai_compat":
        # Prefer per-role override; fall back to the shared openai_*
        # defaults so single-endpoint deployments (Ollama, OpenAI Inc.)
        # don't have to set the long names.
        base_url = s.openai_embed_base_url or s.openai_base_url
        api_key = s.openai_embed_api_key or s.openai_api_key
        return OpenAICompatEmbedding(
            api_key=api_key,
            base_url=base_url,
            model=s.openai_embed_model,
            dim=s.embedding_dim,
            auth_mode=s.openai_embed_auth_mode,
        )
    raise RuntimeError(f"unknown embedding provider: {s.embedding_provider}")


@lru_cache
def get_llm_provider() -> LLMProvider:
    s = get_settings()
    if s.llm_gateway:
        return OpenAICompatLLM(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_chat_model,
            gateway=True,
        )
    if s.llm_provider == "gemini":
        auth_mode, api_key = resolve_gemini_auth()
        return GeminiLLM(
            api_key=api_key,
            model=s.gemini_llm_model,
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    if s.llm_provider == "openai_compat":
        base_url = s.openai_llm_base_url or s.openai_base_url
        api_key = s.openai_llm_api_key or s.openai_api_key
        return OpenAICompatLLM(
            api_key=api_key,
            base_url=base_url,
            model=s.openai_llm_model,
            auth_mode=s.openai_llm_auth_mode,
        )
    raise RuntimeError(f"unknown LLM provider: {s.llm_provider}")
