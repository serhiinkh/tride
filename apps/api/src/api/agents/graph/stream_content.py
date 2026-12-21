"""Read explicit public content blocks, never opaque thought signatures."""

from typing import Any

from langchain_core.messages import AIMessageChunk


def answer_text(chunk: Any) -> str:
    if not isinstance(chunk, AIMessageChunk):
        return ""
    if isinstance(chunk.content, str):
        return chunk.content
    return "".join(
        block.get("text", "")
        for block in chunk.content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def gemini_summary(chunk: Any) -> str:
    """LangChain maps Gemini's part.thought text to thinking blocks.

    Only called for direct Gemini in Thinking mode. No signature or other
    metadata is copied into the activity stream or saved message.
    """
    if not isinstance(chunk, AIMessageChunk) or isinstance(chunk.content, str):
        return ""
    return "".join(
        block.get("thinking", "")
        for block in chunk.content
        if isinstance(block, dict)
        and block.get("type") == "thinking"
        and isinstance(block.get("thinking"), str)
    )
