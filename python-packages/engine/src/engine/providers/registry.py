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
        api_key = (
            ""
            if s.gemini_auth_mode == "vertex_ai"
            else s.gemini_api_key or get_secret_provider().get("gemini-api-key")
        )
        return GeminiEmbedding(
            api_key=api_key,
            model=s.gemini_embed_model,
            dim=s.embedding_dim,
            auth_mode=s.gemini_auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    if s.embedding_provider == "openai_compat":
        # Prefer per-role override; fall back to the shared openai_*
        # defaults so single-endpoint deployments (Ollama, OpenAI Inc.)
        # don't have to set the long names.
        base_url = s.openai_embed_base_url or s.openai_base_url
        api_key = (
            s.openai_embed_api_key
            or s.openai_api_key
            or (
                get_secret_provider().get("openai-api-key")
                if s.openai_embed_auth_mode == "static"
                else ""  # oidc_gcp doesn't need a literal key
            )
        )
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
    if s.llm_provider == "gemini":
        api_key = (
            ""
            if s.gemini_auth_mode == "vertex_ai"
            else s.gemini_api_key or get_secret_provider().get("gemini-api-key")
        )
        return GeminiLLM(
            api_key=api_key,
            model=s.gemini_llm_model,
            auth_mode=s.gemini_auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    if s.llm_provider == "openai_compat":
        base_url = s.openai_llm_base_url or s.openai_base_url
        api_key = (
            s.openai_llm_api_key
            or s.openai_api_key
            or (
                get_secret_provider().get("openai-api-key")
                if s.openai_llm_auth_mode == "static"
                else ""
            )
        )
        return OpenAICompatLLM(
            api_key=api_key,
            base_url=base_url,
            model=s.openai_llm_model,
            auth_mode=s.openai_llm_auth_mode,
        )
    raise RuntimeError(f"unknown LLM provider: {s.llm_provider}")
