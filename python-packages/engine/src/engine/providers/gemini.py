import uuid
from functools import cached_property
from typing import Iterator, Literal

from google import genai
from google.genai import types
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from engine.providers.usage import model_call
from engine.providers.cancellation import cancellable_stream

from engine.providers.base import (
    LlmMessage,
    ToolCall,
    ToolSpec,
    TurnEvent,
    TurnTextChunk,
    TurnThought,
    TurnToolCall,
)


_RETRY = dict(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)


GeminiAuthMode = Literal["api_key", "vertex_ai"]


class GeminiEmbedding:
    """Embedding provider backed by Google Gemini.

    Batches up to 100 inputs per call (Gemini API limit). Retries on transient
    errors with exponential backoff (handles free-tier RPM caps).
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        dim: int,
        *,
        auth_mode: GeminiAuthMode = "api_key",
        project: str = "",
        location: str = "us-central1",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.dim = dim
        self.auth_mode: GeminiAuthMode = auth_mode
        self.project = project
        self.location = location

    @cached_property
    def _client(self) -> genai.Client:
        return _build_client(
            api_key=self.api_key,
            auth_mode=self.auth_mode,
            project=self.project,
            location=self.location,
        )

    @retry(**_RETRY)
    def _embed_one_batch(self, texts: list[str]) -> list[list[float]]:
        with _usage_call(self, "embedding") as usage:
            result = self._client.models.embed_content(
                model=self.model,
                contents=texts,
                config=types.EmbedContentConfig(output_dimensionality=self.dim),
            )
            usage.gemini(getattr(result, "usage_metadata", None), embedding=True)
            return [e.values for e in result.embeddings]

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):
            out.extend(self._embed_one_batch(texts[i : i + 100]))
        return out


class GeminiLLM:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        auth_mode: GeminiAuthMode = "api_key",
        project: str = "",
        location: str = "us-central1",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.auth_mode: GeminiAuthMode = auth_mode
        self.project = project
        self.location = location

    @cached_property
    def _client(self) -> genai.Client:
        return _build_client(
            api_key=self.api_key,
            auth_mode=self.auth_mode,
            project=self.project,
            location=self.location,
        )

    @retry(**_RETRY)
    def generate(self, system: str, user: str) -> str:
        with _usage_call(self) as usage:
            result = self._client.models.generate_content(
                model=self.model,
                contents=user,
                config=types.GenerateContentConfig(system_instruction=system),
            )
            usage.gemini(getattr(result, "usage_metadata", None))
            return result.text or ""

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield text chunks as they arrive from Gemini.

        We deliberately don't wrap iteration in `@retry` — once chunks have
        been yielded to the caller we can't replay the prefix. The initial
        `generate_content_stream` call (which sets up the stream) is cheap and
        fails fast on auth/quota errors; transient failures during iteration
        bubble up and become an `event: error` for the streaming endpoint.
        """
        with _usage_call(self) as usage:
            response = self._client.models.generate_content_stream(
                model=self.model,
                contents=user,
                config=types.GenerateContentConfig(system_instruction=system),
            )
            for chunk in cancellable_stream(response):
                usage.gemini(getattr(chunk, "usage_metadata", None))
                if chunk.text:
                    yield chunk.text

    @retry(**_RETRY)
    def generate_with_tools(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
    ) -> tuple[str | None, list[ToolCall]]:
        """One round of an agentic loop. Translates our tool-use protocol
        to/from Gemini's function-calling primitives.

        Gemini's role model: "user" and "model" only. Tool results live as
        `function_response` parts under "user" turns (the agent reports
        results back as part of the user's side of the conversation).
        Assistant tool calls live as `function_call` parts under "model"
        turns.

        Retried at the setup level — the response is fully buffered (no
        partial state to replay), so this is safe.
        """
        contents = [_to_gemini_content(m) for m in messages]
        function_declarations = [_tool_spec_to_decl(t) for t in tools]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=function_declarations)]
            if function_declarations
            else None,
        )
        with _usage_call(self) as usage:
            result = self._client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )

            usage.gemini(getattr(result, "usage_metadata", None))
            tool_calls = _extract_tool_calls(result)
            if tool_calls:
                return None, tool_calls
            return (result.text or ""), []

    def generate_with_tools_stream(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
        thinking: bool = False,
    ) -> Iterator[TurnEvent]:
        """Streamed planning round. Same shape as `generate_with_tools`
        but yields events as Gemini emits them instead of buffering the
        entire response. Use this for the agent loop so the user sees
        real tokens for the final answer.

        ``thinking=True`` switches Gemini into extended-reasoning mode:
        the provider returns public thought summaries before answering, and
        the SDK marks those parts with `part.thought=True`. We yield
        them as `TurnThought` events so the UI can render them in a
        separate strip. Budget is `-1` (dynamic) — the model decides
        depth per question.

        Not wrapped in `@retry` — once chunks have been yielded we can't
        replay them. The setup call (which is cheap and fails fast on
        auth/quota) is what would benefit from retry; transient failures
        mid-iteration bubble up.
        """
        contents = [_to_gemini_content(m) for m in messages]
        function_declarations = [_tool_spec_to_decl(t) for t in tools]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=function_declarations)]
            if function_declarations
            else None,
            thinking_config=types.ThinkingConfig(
                thinking_budget=-1,  # dynamic — model self-selects depth
                include_thoughts=True,
            )
            if thinking
            else None,
        )
        with _usage_call(self) as usage:
            response = self._client.models.generate_content_stream(
                model=self.model,
                contents=contents,
                config=config,
            )
            for chunk in cancellable_stream(response):
                usage.gemini(getattr(chunk, "usage_metadata", None))
                for cand in getattr(chunk, "candidates", None) or []:
                    content = getattr(cand, "content", None)
                    if content is None:
                        continue
                    for part in getattr(content, "parts", None) or []:
                        text = getattr(part, "text", None)
                        if text:
                            # Gemini marks thought parts with `thought=True`
                            # — same shape as a text part otherwise. Don't
                            # let thoughts bleed into the streamed answer.
                            if getattr(part, "thought", False):
                                yield TurnThought(text=text)
                            else:
                                yield TurnTextChunk(text=text)
                        fc = getattr(part, "function_call", None)
                        if fc is not None:
                            yield TurnToolCall(
                                call=ToolCall(
                                    id=fc.id or f"call_{uuid.uuid4().hex[:8]}",
                                    name=fc.name,
                                    arguments=dict(fc.args or {}),
                                )
                            )


# --- protocol ↔ Gemini SDK adapters ---


def _build_client(
    *,
    api_key: str,
    auth_mode: GeminiAuthMode,
    project: str,
    location: str,
) -> genai.Client:
    http_options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
    if auth_mode == "vertex_ai":
        if not project:
            raise RuntimeError("VERTEX_AI_PROJECT or GCP_PROJECT_ID must be set")
        return genai.Client(
            vertexai=True, project=project, location=location, http_options=http_options
        )
    return genai.Client(api_key=api_key, http_options=http_options)


def _tool_spec_to_decl(spec: ToolSpec) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name=spec.name,
        description=spec.description,
        # The SDK accepts either `parameters` (its OpenAPI-ish schema
        # type) or `parameters_json_schema` (raw JSON Schema dict). The
        # latter is simpler for us — we author tools as plain dicts.
        parameters_json_schema=spec.parameters_schema,
    )


def _to_gemini_content(m: LlmMessage) -> types.Content:
    """Map our LlmMessage onto a Gemini `Content`."""
    if m.role == "user":
        return types.Content(role="user", parts=[types.Part(text=m.content)])
    if m.role == "tool":
        # Tool results go on the "user" side in Gemini. Body is the JSON
        # the agent computed (we wrap in a single-key dict because Gemini
        # expects an object response, not a bare string).
        return types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=m.tool_call_id,
                        name=m.tool_name or "tool",
                        response={"result": m.content},
                    )
                )
            ],
        )
    # assistant
    parts: list[types.Part] = []
    if m.content:
        parts.append(types.Part(text=m.content))
    for call in m.tool_calls:
        parts.append(
            types.Part(
                function_call=types.FunctionCall(
                    id=call.id,
                    name=call.name,
                    args=call.arguments,
                )
            )
        )
    return types.Content(role="model", parts=parts)


def _extract_tool_calls(result) -> list[ToolCall]:
    """Pull `function_call` parts out of the response. Gemini may return
    multiple in one turn (parallel calls), and assigns its own id when
    present; we synthesize one if not so the agent can correlate
    results."""
    out: list[ToolCall] = []
    candidates = getattr(result, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        if content is None:
            continue
        for part in getattr(content, "parts", None) or []:
            fc = getattr(part, "function_call", None)
            if fc is None:
                continue
            out.append(
                ToolCall(
                    id=fc.id or f"call_{uuid.uuid4().hex[:8]}",
                    name=fc.name,
                    arguments=dict(fc.args or {}),
                )
            )
    return out


def _usage_call(provider, kind="generation"):
    name = "vertex_ai" if provider.auth_mode == "vertex_ai" else "gemini"
    return model_call(
        provider=name,
        model=provider.model,
        kind=kind,
        pricing_provider=name,
        location=provider.location,
    )
