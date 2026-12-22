"""OpenAI-compatible LLM + embedding provider.

Talks to anything that exposes the OpenAI Chat Completions / Embeddings
API surface: OpenAI Inc., Ollama, vLLM, OpenRouter, Together, Groq,
Anyscale, Fireworks, LM Studio, etc. One adapter, many backends.

Mirrors the [GeminiLLM][engine.providers.gemini.GeminiLLM] pattern so
the two providers behave identically from the agent's perspective:
- `@cached_property` lazy-init of the SDK client.
- `@retry` on buffered methods (we can replay the request).
- NO `@retry` on streaming methods (yielded chunks can't be replayed).
- Translation helpers between our protocol types and OpenAI's wire format.

Limitations vs. Gemini:
- Thinking mode is accepted but ignored. OpenAI Inc.'s API has no
  thinking flag; OSS thinking models (DeepSeek-R1, Qwen-QwQ) emit
  `<think>...</think>` blocks that flow through as regular text
  for now. A `<think>` parser could later promote them into
  TurnThought events (model-specific, parked).
"""

from __future__ import annotations

import json
import logging
import uuid
from functools import cached_property
from typing import Any, Iterator, Literal
from urllib.parse import urlparse

import httpx
from openai import OpenAI
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from engine.providers.base import (
    LlmMessage,
    ToolCall,
    ToolSpec,
    ToolChoice,
    TurnEvent,
    TurnTextChunk,
    TurnToolCall,
)
from engine.providers.gateway import gateway_headers
from engine.providers.usage import model_call
from engine.providers.cancellation import cancellable_stream
from engine.config import get_settings

log = logging.getLogger(__name__)


_RETRY = dict(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)


# Known output dimensions for popular embedding models. The configured
# `EMBEDDING_DIM` MUST match — the `chunks.embedding` pgvector column
# type is fixed at first migration, so a mismatch fails every chunk
# insert. Use this table to pick the right dim before `make migrate`.
# See pgvector docs: https://github.com/pgvector/pgvector#vector-functions
KNOWN_EMBEDDING_DIMS: dict[str, int] = {
    # OpenAI Inc.
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    # Ollama / OSS commonly served
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "bge-base-en-v1.5": 768,
    "bge-large-en-v1.5": 1024,
    "bge-m3": 1024,
    "all-minilm": 384,
    "all-mpnet-base-v2": 768,
    "multilingual-e5-large": 1024,
}


def _warn_if_dim_mismatch(model: str, configured_dim: int) -> None:
    """Log loudly at provider construction if the user's `EMBEDDING_DIM`
    doesn't match the configured model's known output dim. We can't fix
    it (the schema is already migrated by the time anyone calls embed)
    but we can save them an hour of confused INSERT errors."""
    expected = KNOWN_EMBEDDING_DIMS.get(model)
    if expected is None:
        # Unknown model — could be a fine-tune, a private deployment, or
        # just something we haven't catalogued. Trust the user.
        log.info(
            "openai_compat: %r is not in our known-dim table; trusting "
            "EMBEDDING_DIM=%d. Verify the model dimension before migrating.",
            model,
            configured_dim,
        )
        return
    if expected != configured_dim:
        log.error(
            "openai_compat: EMBEDDING_DIM=%d does NOT match %r's expected "
            "output dim of %d. Vector inserts will fail. Either set "
            "EMBEDDING_DIM=%d in .env or terraform.tfvars (and re-migrate "
            "against an empty DB) or pick a different model.",
            configured_dim,
            model,
            expected,
            expected,
        )


AuthMode = Literal["static", "oidc_gcp"]


def _build_openai_client(*, api_key: str, base_url: str, auth_mode: AuthMode) -> OpenAI:
    """Construct the OpenAI SDK client with optional GCP OIDC auth.

    `static` mode is the simple path: api_key is the literal Bearer
    token. `oidc_gcp` mode swaps in a custom httpx.Client with a
    request hook that mints + caches a fresh OIDC token (audience =
    base_url's scheme+host) before each call. The google-auth library
    handles refresh — tokens are valid for ~1h and re-fetched on
    expiry. Used to call internal Cloud Run services protected by
    `roles/run.invoker`.
    """
    if auth_mode == "static":
        return OpenAI(api_key=api_key or "unused", base_url=base_url, max_retries=0)

    # auth_mode == "oidc_gcp" — lazily import google-auth so non-cloud
    # deployments don't pay the import cost. The dep is already pulled
    # transitively by google-cloud-pubsub (engine/queues/pubsub.py).
    from google.auth import default as google_default_credentials  # lazy: cloud-only
    from google.auth.transport.requests import Request as _GoogleAuthRequest  # lazy
    from google.oauth2 import id_token as google_id_token  # lazy

    parsed = urlparse(base_url)
    audience = f"{parsed.scheme}://{parsed.netloc}"

    # google-auth's id_token.fetch_id_token wants a Request object; reuse
    # one across hook invocations. Token cache is held by the OIDC token
    # source which fetch_id_token returns.
    auth_request = _GoogleAuthRequest()
    # Use the default service-account credentials of the current
    # process. On Cloud Run these come from the metadata server.
    google_default_credentials()  # ensures default creds resolvable; raises if not

    def _inject_oidc_token(request: httpx.Request) -> None:
        token = google_id_token.fetch_id_token(auth_request, audience)
        request.headers["Authorization"] = f"Bearer {token}"

    http_client = httpx.Client(
        event_hooks={"request": [_inject_oidc_token]},
        timeout=httpx.Timeout(connect=10.0, read=600.0, write=10.0, pool=10.0),
    )
    # api_key here is meaningless (the hook overwrites Authorization),
    # but the SDK requires a non-empty value.
    return OpenAI(api_key="oidc", base_url=base_url, http_client=http_client, max_retries=0)


class OpenAICompatEmbedding:
    """Embedding provider for any OpenAI-compatible endpoint.

    Batching matches `GeminiEmbedding` (≤100 texts per call) — keeps
    latency predictable and retries cheaper than the SDK's higher
    per-call ceiling would.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        dim: int,
        auth_mode: AuthMode = "static",
        *,
        gateway: bool = False,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.dim = dim
        self.auth_mode = auth_mode
        self.gateway = gateway
        _warn_if_dim_mismatch(model, dim)

    @cached_property
    def _client(self) -> OpenAI:
        return _build_openai_client(
            api_key=self.api_key, base_url=self.base_url, auth_mode=self.auth_mode
        )

    @retry(**_RETRY)
    def _embed_one_batch(self, texts: list[str]) -> list[list[float]]:
        with _usage_call(self, "embedding") as usage:
            result = self._client.embeddings.create(
                model=self.model,
                input=texts,
                **(
                    {
                        "extra_headers": gateway_headers("embedding"),
                        "dimensions": self.dim,
                        "encoding_format": "float",
                    }
                    if self.gateway
                    else {}
                ),
            )
            usage.openai(
                getattr(result, "usage", None), embedding=True, reported_usd=_reported_usd(self)
            )
            data = sorted(result.data, key=lambda item: item.index) if self.gateway else result.data
            return [d.embedding for d in data]

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):
            batch = texts[i : i + 100]
            vectors = self._embed_one_batch(batch)
            # Validate outside the retry loop: an incompatible model must not
            # cause repeated billable requests for the same deterministic error.
            if self.gateway and (
                len(vectors) != len(batch) or any(len(vector) != self.dim for vector in vectors)
            ):
                raise ValueError(
                    "Gateway embeddings must return one vector per input with EMBEDDING_DIM dimensions"
                )
            out.extend(vectors)
        return out


class OpenAICompatLLM:
    """LLM provider for any OpenAI-compatible chat endpoint. See module
    docstring for the trade-offs vs. Gemini."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        auth_mode: AuthMode = "static",
        *,
        gateway: bool = False,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.auth_mode = auth_mode
        self.gateway = gateway

    def _request_options(self, *, stream: bool = False) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if self.gateway:
            options["extra_headers"] = gateway_headers("generation")
        if stream:
            options["stream_options"] = {"include_usage": True}
        return options

    @cached_property
    def _client(self) -> OpenAI:
        return _build_openai_client(
            api_key=self.api_key, base_url=self.base_url, auth_mode=self.auth_mode
        )

    @retry(**_RETRY)
    def generate(self, system: str, user: str) -> str:
        with _usage_call(self) as usage:
            result = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                **self._request_options(),
            )
            usage.openai(getattr(result, "usage", None), reported_usd=_reported_usd(self))
            return (result.choices[0].message.content or "") if result.choices else ""

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield text chunks as they arrive. No `@retry` — once we yield
        the prefix we can't replay. The setup call is cheap and fails
        fast on auth/quota; transient errors mid-iteration bubble up."""
        with _usage_call(self) as usage:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                stream=True,
                **self._request_options(stream=True),
            )
            for chunk in cancellable_stream(response):
                usage.openai(getattr(chunk, "usage", None), reported_usd=_reported_usd(self))
                if not chunk.choices:
                    continue
                text = chunk.choices[0].delta.content
                if text:
                    yield text

    @retry(**_RETRY)
    def generate_with_tools(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
    ) -> tuple[str | None, list[ToolCall]]:
        """Buffered planning round. Used by tests / non-streaming
        callers; the agent loop uses `generate_with_tools_stream`."""
        with _usage_call(self) as usage:
            result = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, *_to_openai_messages(messages)],
                tools=_tool_specs_to_openai(tools) or None,
                **self._request_options(),
            )
            usage.openai(getattr(result, "usage", None), reported_usd=_reported_usd(self))
            if not result.choices:
                return "", []
            msg = result.choices[0].message
            calls = _extract_tool_calls(msg)
            if calls:
                return None, calls
            return (msg.content or ""), []

    def generate_with_tools_stream(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
        thinking: bool = False,  # noqa: ARG002 — see module docstring
        tool_choice: ToolChoice = "auto",
    ) -> Iterator[TurnEvent]:
        """Streamed planning round. Translates between our `TurnEvent`
        union and OpenAI's `delta` chunks. The hard part is tool calls:
        OpenAI streams `function.arguments` as a string fragment per
        chunk, keyed by `delta.tool_calls[i].index`. We accumulate per
        index and yield each `TurnToolCall` once its arguments parse
        cleanly (typically when `finish_reason` flips to "tool_calls").

        ``thinking`` is currently ignored — the OpenAI API surface has
        no thinking flag, and OSS reasoning models (DeepSeek-R1,
        Qwen-QwQ) emit `<think>...</think>` blocks as regular text.
        """
        with _usage_call(self) as usage:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, *_to_openai_messages(messages)],
                tools=_tool_specs_to_openai(tools) or None,
                **({"tool_choice": "required"} if tool_choice == "required" and tools else {}),
                stream=True,
                **self._request_options(stream=True),
            )

            # Per-index accumulator: {index: {"id", "name", "args_buffer"}}.
            tool_buf: dict[int, dict[str, str]] = {}

            for chunk in cancellable_stream(response):
                usage.openai(getattr(chunk, "usage", None), reported_usd=_reported_usd(self))
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                delta = choice.delta

                text = getattr(delta, "content", None)
                if text:
                    yield TurnTextChunk(text=text)

                tcs = getattr(delta, "tool_calls", None) or []
                for tc in tcs:
                    _accumulate_tool_call(tc, tool_buf)

        # Stream ended — finalize any accumulated tool calls. We do this
        # at the end (rather than on `finish_reason == "tool_calls"`)
        # because finish_reason isn't always reliable across providers.
        for call in _finalize_tool_calls(tool_buf):
            yield TurnToolCall(call=call)


# --- protocol ↔ OpenAI SDK adapters ---


def _to_openai_messages(messages: list[LlmMessage]) -> list[dict[str, Any]]:
    """Map our LlmMessage list onto OpenAI's `messages` array. Roles:
    user → user; assistant (with optional tool_calls) → assistant;
    tool → tool with tool_call_id."""
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            out.append({"role": "user", "content": m.content})
        elif m.role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": m.tool_call_id or "",
                    "content": m.content,
                }
            )
        else:  # assistant
            entry: dict[str, Any] = {"role": "assistant", "content": m.content or None}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {
                            "name": c.name,
                            "arguments": json.dumps(c.arguments),
                        },
                    }
                    for c in m.tool_calls
                ]
            out.append(entry)
    return out


def _tool_specs_to_openai(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters_schema,
            },
        }
        for t in tools
    ]


def _extract_tool_calls(message: Any) -> list[ToolCall]:
    """Pull `tool_calls` out of a buffered (non-streaming) chat message."""
    out: list[ToolCall] = []
    for tc in getattr(message, "tool_calls", None) or []:
        fn = getattr(tc, "function", None)
        if fn is None:
            continue
        try:
            args = json.loads(fn.arguments or "{}")
        except json.JSONDecodeError:
            log.warning("openai_compat: tool call %r has malformed args, skipping", tc.id)
            continue
        out.append(
            ToolCall(
                id=tc.id or f"call_{uuid.uuid4().hex[:8]}",
                name=fn.name,
                arguments=args,
            )
        )
    return out


def _accumulate_tool_call(tc: Any, buf: dict[int, dict[str, str]]) -> None:
    """OpenAI streams tool calls one fragment per chunk. Each delta
    carries an `index` (the only stable correlator), an optional `id`
    (only present on the first delta of a call), and partial `name` /
    `arguments` strings. Concatenate them into the per-index buffer."""
    idx = getattr(tc, "index", None)
    if idx is None:
        return
    entry = buf.setdefault(idx, {"id": "", "name": "", "args_buffer": ""})
    if tc.id:
        entry["id"] = tc.id
    fn = getattr(tc, "function", None)
    if fn is None:
        return
    if fn.name:
        entry["name"] = fn.name
    if fn.arguments:
        entry["args_buffer"] += fn.arguments


def _finalize_tool_calls(buf: dict[int, dict[str, str]]) -> Iterator[ToolCall]:
    """Walk the accumulator in index order, parse JSON args, and yield
    one ToolCall per accumulated entry. Skips (with a warning) any call
    whose arguments don't parse — better than crashing the whole turn."""
    for idx in sorted(buf.keys()):
        entry = buf[idx]
        if not entry["name"]:
            log.warning("openai_compat: tool call at index %d has no name, skipping", idx)
            continue
        try:
            args = json.loads(entry["args_buffer"] or "{}")
        except json.JSONDecodeError:
            log.warning(
                "openai_compat: tool call %r has malformed args %r, skipping",
                entry["name"],
                entry["args_buffer"],
            )
            continue
        yield ToolCall(
            id=entry["id"] or f"call_{uuid.uuid4().hex[:8]}",
            name=entry["name"],
            arguments=args,
        )


def _reported_usd(provider):
    return provider.gateway and get_settings().llm_gateway_adapter == "litellm"


def _usage_call(provider, kind="generation"):
    pricing_provider = (
        "openai"
        if not provider.gateway and urlparse(provider.base_url).hostname == "api.openai.com"
        else None
    )
    return model_call(
        provider="openai_compat",
        model=provider.model,
        kind=kind,
        route="gateway" if provider.gateway else "direct",
        pricing_provider=pricing_provider,
    )
