"""Factory for the synthesizer's LangChain chat model.

Why a small wrapper around `engine.config.get_settings()` instead of
using `engine.providers.get_llm_provider()` directly: the synthesizer
streams its output, and LangGraph's `astream` integration plugs in
cleanly with LangChain's `BaseChatModel.stream()` callbacks. Going
through our own provider abstraction here would mean re-implementing
the streaming-event plumbing the runner expects.

For non-streaming calls (orchestrator rounds, summarization), keep using
`get_llm_provider()` — they don't need the LangChain integration and
staying provider-agnostic there is more important.

Thinking mode: `ChatGoogleGenerativeAI` accepts `thinking_budget` as a
constructor kwarg (>=2.x). When the request has `thinking=True`, we
pass a non-zero budget so Gemini surfaces extended reasoning. The
openai_compat path ignores it (mirrors `OpenAICompatLLM.stream`'s
existing behavior).
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel

from engine.chosen_models import with_chosen_models
from engine.config import get_settings
from engine.model_choice import choose_model
from engine.providers import resolve_gemini_auth
from engine.providers.gateway import gateway_headers
from engine.providers.gemini import supports_thinking_level

log = logging.getLogger(__name__)

# When thinking is on, Gemini decides how much budget to spend up to
# this cap. The model dynamically uses less for trivial questions.
_THINKING_BUDGET_TOKENS = 8192


def get_synthesizer_chat_model(*, thinking: bool = False) -> BaseChatModel:
    """Build the chat model the synthesizer streams from. Honors the
    configured `BASE_MODEL` (so the cloud deploy with private vLLM works the same way the
    rest of the LLM surface does)."""
    s = with_chosen_models(get_settings())
    if s.llm_gateway:
        return _openai_compat(gateway=True)
    if choose_model(s, "base").provider == "gemini":
        auth_mode, _ = resolve_gemini_auth()
        if auth_mode == "vertex_ai":
            raise RuntimeError("Vertex AI Gemini uses the direct provider path")
        return _gemini(thinking=thinking)
    return _openai_compat()


def _gemini(*, thinking: bool) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI  # lazy: optional dep path

    s = with_chosen_models(get_settings())
    _, api_key = resolve_gemini_auth()
    model = choose_model(s, "base").model
    kwargs: dict[str, Any] = {
        "model": model,
        "google_api_key": api_key,
        "max_retries": 0,
    }
    if thinking:
        # Gemini 2.x supports `thinking_budget` directly on the constructor.
        # 0 means no thinking, -1 means dynamic, positive integer caps it.
        # We use a cap rather than -1 so a runaway question can't burn
        # the entire 32k thinking budget on its own.
        kwargs["thinking_budget"] = _THINKING_BUDGET_TOKENS
        kwargs["include_thoughts"] = True
    elif s.chat_thinking_level and supports_thinking_level(model):
        kwargs["thinking_level"] = s.chat_thinking_level
    return ChatGoogleGenerativeAI(**kwargs)


def _openai_compat(*, gateway: bool = False) -> BaseChatModel:
    """OpenAI-compatible synthesizer. Honors the same
    auth_mode pattern as `engine.providers.openai_compat.OpenAICompatLLM`,
    so cloud deploys with private vLLM behind IAM work end-to-end."""
    from langchain_openai import ChatOpenAI  # lazy: optional dep path

    s = with_chosen_models(get_settings())
    if gateway:
        return ChatOpenAI(
            model=s.llm_gateway_chat_model,
            base_url=s.llm_gateway,
            api_key=s.llm_gateway_api_key or "unused",
            default_headers=gateway_headers("chat.synthesize"),
            stream_usage=True,
            use_responses_api=False,
            max_retries=0,
        )
    choice = choose_model(s, "base")

    kwargs: dict[str, Any] = {
        "model": choice.model,
        "base_url": choice.base_url,
        "api_key": choice.api_key or "unused",
        "stream_usage": True,
        "max_retries": 0,
    }

    if choice.auth_mode == "oidc_gcp":
        # Mirror engine.providers.openai_compat._build_openai_client's
        # OIDC path. `langchain-openai` accepts `http_client=` so the
        # OIDC-injecting httpx.Client flows through the same way.
        kwargs["http_client"] = _build_oidc_http_client(choice.base_url)
        kwargs["api_key"] = "oidc"  # placeholder; hook overrides Authorization

    if choice.reasoning:
        kwargs["reasoning_effort"] = choice.reasoning
    return ChatOpenAI(**kwargs)


def _build_oidc_http_client(base_url: str):
    """OIDC-injecting httpx.Client. Lifted from openai_compat — same
    pattern, just exposed for the LangChain client too. Lazy imports
    keep non-cloud installs from paying for google-auth at module load."""
    from urllib.parse import urlparse

    import httpx
    from google.auth import default as google_default_credentials  # lazy: cloud-only
    from google.auth.transport.requests import Request as _GoogleAuthRequest  # lazy
    from google.oauth2 import id_token as google_id_token  # lazy

    parsed = urlparse(base_url)
    audience = f"{parsed.scheme}://{parsed.netloc}"
    auth_request = _GoogleAuthRequest()
    google_default_credentials()  # raises if no creds resolvable

    def _inject(request: httpx.Request) -> None:
        token = google_id_token.fetch_id_token(auth_request, audience)
        request.headers["Authorization"] = f"Bearer {token}"

    return httpx.Client(
        event_hooks={"request": [_inject]},
        timeout=httpx.Timeout(connect=10.0, read=600.0, write=10.0, pool=10.0),
    )
