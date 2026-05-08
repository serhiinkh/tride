from dataclasses import dataclass, field
from typing import Any, Iterator, Literal, Protocol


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
        """One round of an agentic loop. Sends `system` + `messages` to the
        model with the available `tools`, and returns either:
        - `(text, [])` — the model produced a final answer; agent terminates.
        - `(None, [calls...])` — the model asked the agent to invoke
          functions. Caller executes them, appends results as
          `role="tool"` messages, and calls `generate_with_tools` again.

        Implementations must always return one branch or the other —
        never both, never neither.
        """
        ...
