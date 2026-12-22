"""Agent-layer types shared between the runner (graph) and the
service layer (chat_service). Lives outside `agents/graph/` so
chat_service doesn't have to import from a graph-internal module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from engine.dto import CitationDTO


@dataclass
class AgentEvent:
    """Discriminated event the agent emits. The streaming endpoint
    maps these to SSE events. Variants:

    - kind="tool_call":   {id, name, arguments}
    - kind="tool_result": {id, name, summary}
    - kind="citations":   {citations}        (cumulative live citation
                                              snapshot — UI uses to
                                              promote [N] markers as
                                              the synthesizer streams)
    - kind="text_chunk":  {text}              (final-answer streaming;
                                              ONLY synthesizer chunks)
    - kind="done":        {citations, full_text, tool_events}
    - kind="error":       {message}
    """

    kind: str
    data: dict[str, Any]


class InterruptedAnswer(BaseModel):
    """Saved answer context available for an explicit continuation request."""

    question: str
    partial_answer: str
    citations: list[CitationDTO]
