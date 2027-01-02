from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from engine.chosen_models import with_chosen_models
from engine.config import Settings, get_settings
from engine.model_choice import (
    GEMINI_EMBEDDING_SIZE,
    ModelChoice,
    choose_model,
    stored_embedding_model,
)
from engine.providers.base import EmbeddingProvider, LLMProvider
from engine.vectors import VectorSet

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


def vertex_llm_location() -> str:
    """Where Vertex AI runs the language model. "eu" and "us" keep the processing
    there. "global" can process a request in any country."""
    s = get_settings()
    if s.vertex_ai_llm_location:
        return s.vertex_ai_llm_location
    area = s.vertex_ai_location.split("-")[0]
    return {"europe": "eu", "eu": "eu", "us": "us"}.get(area, "global")


def new_database_vector_size() -> int:
    """Vector size for a new database. Only the first migrations use this."""
    s = get_settings()
    choice = None if s.llm_gateway else choose_model(s, "embedding")
    if choice and choice.size:
        return choice.size
    if choice and choice.provider == "gemini":
        return GEMINI_EMBEDDING_SIZE
    # lazy: slow to load, and most requests need no model
    from engine.providers.openai_compat import measure_vector_size

    if choice is None:
        return measure_vector_size(
            s.llm_gateway_api_key, s.llm_gateway, s.llm_gateway_embedding_model
        )
    return measure_vector_size(choice.api_key, choice.base_url, choice.model, choice.auth_mode)


@lru_cache
def get_embedding_provider(vectors: VectorSet) -> EmbeddingProvider:
    """The model that made these vectors."""
    s = get_settings()
    choice = None
    if not s.llm_gateway:
        choice = stored_embedding_model(s, vectors.model, vectors.provider)
    return build_embedding_provider(vectors.size, choice)


def build_embedding_provider(dim: int, choice: ModelChoice | None = None) -> EmbeddingProvider:
    """The model from the settings, or the given one. Needs no database."""
    s = get_settings()
    if s.llm_gateway:
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatEmbedding

        return OpenAICompatEmbedding(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_embedding_model,
            dim=dim,
            gateway=True,
        )
    choice = choice or choose_model(s, "embedding")
    if choice.provider == "gemini":
        # lazy: slow to load, and most requests need no model
        from engine.providers.gemini import GeminiEmbedding

        auth_mode, api_key = resolve_gemini_auth()
        return GeminiEmbedding(
            api_key=api_key,
            model=choice.model,
            dim=dim,
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=s.vertex_ai_location,
        )
    # lazy: slow to load, and most requests need no model
    from engine.providers.openai_compat import OpenAICompatEmbedding

    return OpenAICompatEmbedding(
        api_key=choice.api_key,
        base_url=choice.base_url,
        model=choice.model,
        dim=dim,
        auth_mode=choice.auth_mode,
    )


def get_llm_provider() -> LLMProvider:
    """The answer model of now. An admin can change it while Tride runs."""
    return _llm_provider(with_chosen_models(get_settings()).base_model)


@lru_cache
def _llm_provider(base_model: str) -> LLMProvider:
    return build_llm_provider(get_settings().model_copy(update={"base_model": base_model}))


def build_llm_provider(s: Settings) -> LLMProvider:
    """The model from these settings. Needs no database."""
    if s.llm_gateway:
        # lazy: slow to load, and most requests need no model
        from engine.providers.openai_compat import OpenAICompatLLM

        return OpenAICompatLLM(
            api_key=s.llm_gateway_api_key,
            base_url=s.llm_gateway,
            model=s.llm_gateway_chat_model,
            gateway=True,
        )
    choice = choose_model(s, "base")
    if choice.provider == "gemini":
        # lazy: slow to load, and most requests need no model
        from engine.providers.gemini import GeminiLLM

        auth_mode, api_key = resolve_gemini_auth()
        return GeminiLLM(
            api_key=api_key,
            model=choice.model,
            auth_mode=auth_mode,
            project=s.vertex_ai_project or s.gcp_project_id,
            location=vertex_llm_location(),
        )
    # lazy: slow to load, and most requests need no model
    from engine.providers.openai_compat import OpenAICompatLLM
    from engine.providers.openai_responses import OpenAIResponsesLLM

    # OpenAI's models take tools in the older API only without reasoning.
    responses = choice.provider == "openai" and choice.reasoning != "none"
    return (OpenAIResponsesLLM if responses else OpenAICompatLLM)(
        api_key=choice.api_key,
        base_url=choice.base_url,
        model=choice.model,
        auth_mode=choice.auth_mode,
        reasoning=choice.reasoning,
    )
