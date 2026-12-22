from dataclasses import dataclass, field
from typing import Any, Iterator, Literal, Protocol, Union


class EmbeddingProvider(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


# --- Tool-use types (used by the chat agent) ---


@dataclass
class ToolSpec:
    """Declarative description of a function the model may call. Mirrors
    Gemini's `FunctionDeclaration` shape: a name, a one-line description,
    and a JSON-Schema fragment for parameters. Keep descriptions short —
    they go into every planning prompt and consume tokens."""

    name: str
    description: str
    parameters_schema: dict[str, Any]


@dataclass
class ToolCall:
    """A function-invocation request emitted by the model. `id` is opaque
    string we generate so a follow-up `ToolResult` can reference it; some
    providers (e.g. Gemini's older API surface) don't expose call ids
    natively, so the agent assigns one before sending the result back."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolResult:
    call_id: str
    name: str
    content: str  # JSON-stringified output; provider passes it through verbatim


@dataclass
class LlmMessage:
    """One conversational turn for tool-using providers. Roles:
    - "user": user-authored question.
    - "assistant": model output. May carry `tool_calls` instead of (or
      alongside) text — when present, it's the model asking the agent to
      run a function; the agent appends `role="tool"` messages with
      results, then loops.
    - "tool": result of a single `ToolCall`. `tool_call_id` references
      the assistant call's id."""

    role: Literal["user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Set on role="tool" only — references the assistant call this is
    # responding to, plus the tool's name (Gemini wants both echoed back).
    tool_call_id: str | None = None
    tool_name: str | None = None
    # Set on role="assistant" only: the provider's own record of the turn
    # (for Gemini, the model Content with its thought signatures). Opaque
    # and in-memory only: providers that need it echo it back verbatim on
    # the next round. Never log, display or persist it.
    provider_state: Any = field(default=None, repr=False, compare=False)


@dataclass
class TurnTextChunk:
    """A piece of streamed text from one planning round."""

    text: str


@dataclass
class TurnToolCall:
    """A function-invocation request emitted mid-stream by the model.
    Function-calling parts arrive atomically (Gemini doesn't stream the
    arguments piece-by-piece); the agent buffers all calls in a turn and
    executes them once the stream ends."""

    call: ToolCall


@dataclass
class TurnThought:
    """A streamed chunk of the provider's public reasoning summary — emitted only
    when thinking mode is on. UI surfaces these separately from the
    final-answer text (activity list), and they don't count toward
    the persisted assistant message content."""

    text: str


@dataclass
class TurnNativeState:
    """Emitted once at the end of a round by providers that must receive
    their own turn back verbatim (Gemini thought signatures). The loop
    stores it on the assistant `LlmMessage.provider_state`."""

    state: Any = field(repr=False)


ToolChoice = Literal["auto", "required"]

# Discriminated union the agent loop iterates per round.
TurnEvent = Union[TurnTextChunk, TurnToolCall, TurnThought, TurnNativeState]


class LLMProvider(Protocol):
    def generate(self, system: str, user: str) -> str: ...

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield partial text chunks as they arrive from the model.

        Concatenating all yielded chunks should equal what `generate()` would
        return. Used by the chat-streaming path; block-and-show callers stick
        with `generate()`.
        """
        ...

    def generate_with_tools(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
    ) -> tuple[str | None, list[ToolCall]]:
        """Buffered (non-streaming) variant of `generate_with_tools_stream`.
        Returns either `(text, [])` (final answer) or `(None, [calls...])`
        (agent should execute and loop). Useful for tests and any caller
        that doesn't need token-by-token output."""
        ...

    def generate_with_tools_stream(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
        thinking: bool = False,
        tool_choice: ToolChoice = "auto",
    ) -> Iterator[TurnEvent]:
        """One round of an agentic loop, STREAMED. Yields `TurnTextChunk`
        as text arrives, `TurnToolCall` as the model emits each function
        call, and `TurnThought` for provider reasoning summaries when thinking is
        enabled. A single round may yield any mix (text-only, calls-only,
        or a "thought" preface before tool calls). The caller drains the
        iterator, accumulates calls, and decides:

        - If any TurnToolCall events occurred → execute them, append
          results, loop.
        - Otherwise → the streamed text was the final answer.

        ``thinking=True`` enables the model's extended-reasoning mode
        (Gemini's `thinking_config` with dynamic budget). The model
        decides per-question how much to think; trivial lookups stay
        fast, complex synthesis gets more reasoning. Thought content is
        surfaced via TurnThought events.

        ``tool_choice="required"`` makes the model call at least one tool
        in this round instead of writing text.
        """
        ...
