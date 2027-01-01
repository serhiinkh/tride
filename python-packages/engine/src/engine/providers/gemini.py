import re
import uuid
from typing import Iterator, Literal

from google import genai
from google.genai import types
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from engine.config import get_settings
from engine.providers._shared_client import shared_client
from engine.providers.usage import model_call
from engine.providers.cancellation import cancellable_stream

from engine.providers.base import (
    LlmMessage,
    ToolCall,
    ToolSpec,
    ToolChoice,
    TurnEvent,
    TurnNativeState,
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

    @shared_client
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
                # Newer models join plain texts into one vector. Each text on its own stays separate.
                contents=texts
                if self.model == "gemini-embedding-001"
                else [types.Content(parts=[types.Part(text=text)]) for text in texts],
                config=types.EmbedContentConfig(output_dimensionality=self.dim),
            )
            usage.gemini(getattr(result, "usage_metadata", None), embedding=True)
            vectors = [e.values for e in result.embeddings]
            if len(vectors) != len(texts):
                raise ValueError(
                    f"{self.model} returned {len(vectors)} vectors for {len(texts)} texts"
                )
            return vectors

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):
            out.extend(self._embed_one_batch(texts[i : i + 100]))
        return out


def supports_thinking_level(model: str) -> bool:
    """Levels came with Gemini 3. Older models take a token budget instead."""
    match = re.match(r"gemini-(\d+)?", model)
    # Newer names such as gemini-helium have no number.
    return match is not None and int(match.group(1) or 4) >= 3


def thinking_level_config(model: str, level: str) -> types.ThinkingConfig | None:
    """None leaves the choice to the model, which means "high" on Gemini 4."""
    if not level or not supports_thinking_level(model):
        return None
    return types.ThinkingConfig(thinking_level=types.ThinkingLevel(level.upper()))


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

    @shared_client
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
                # Labels, overviews and short answers from given text. The model's own
                # default is "high", and thinking is billed as output.
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    thinking_config=thinking_level_config(self.model, "low"),
                ),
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
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    thinking_config=thinking_level_config(
                        self.model, get_settings().chat_thinking_level
                    ),
                ),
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
        contents = _to_gemini_contents(messages)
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
        tool_choice: ToolChoice = "auto",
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
        contents = _to_gemini_contents(messages)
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
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="ANY")
            )
            if tool_choice == "required" and function_declarations
            else None,
        )
        # Every part of the model's turn, as returned. Gemini requires its
        # thought signatures back verbatim on the next round of a tool loop.
        native_parts: list[types.Part] = []
        with _usage_call(self) as usage:
            response = self._client.models.generate_content_stream(
                model=self.model,
                contents=contents,
                config=config,
            )
            for chunk in cancellable_stream(response):
                usage.gemini(getattr(chunk, "usage_metadata", None))
                for cand in (getattr(chunk, "candidates", None) or [])[:1]:
                    content = getattr(cand, "content", None)
                    if content is None:
                        continue
                    for part in getattr(content, "parts", None) or []:
                        native_parts.append(part)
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
                                    id=fc.id or _synthetic_call_id(),
                                    name=fc.name,
                                    arguments=dict(fc.args or {}),
                                )
                            )
        if tools and native_parts:
            yield TurnNativeState(state=types.Content(role="model", parts=native_parts))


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


# Prefix for call IDs Tride invents when Gemini returns none. They pair
# calls with results locally and are never sent back to Google.
_SYNTHETIC_CALL_PREFIX = "tride_call_"


def _synthetic_call_id() -> str:
    return f"{_SYNTHETIC_CALL_PREFIX}{uuid.uuid4().hex[:8]}"


def _native_call_id(call_id: str | None) -> str | None:
    if not call_id or call_id.startswith(_SYNTHETIC_CALL_PREFIX):
        return None
    return call_id


def _to_gemini_contents(messages: list[LlmMessage]) -> list[types.Content]:
    """Map a conversation onto Gemini contents. Results for calls made in
    the same model turn go back together in one user turn, as Gemini
    expects for parallel function calls."""
    out: list[types.Content] = []
    for m in messages:
        content = _to_gemini_content(m)
        previous = out[-1] if out else None
        if (
            m.role == "tool"
            and previous is not None
            and previous.role == "user"
            and previous.parts
            and all(part.function_response is not None for part in previous.parts)
        ):
            previous.parts.extend(content.parts or [])
            continue
        out.append(content)
    return out


def _to_gemini_content(m: LlmMessage) -> types.Content:
    """Map our LlmMessage onto a Gemini `Content`. An assistant turn that
    came from Gemini is sent back exactly as returned (thought signatures
    included); rebuilding it from text and calls would drop them."""
    if m.role == "assistant" and isinstance(m.provider_state, types.Content):
        return m.provider_state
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
                        id=_native_call_id(m.tool_call_id),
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
                    id=_native_call_id(call.id),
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
                    id=fc.id or _synthetic_call_id(),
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
