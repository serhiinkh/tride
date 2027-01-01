"""Tool calls through OpenAI's Responses API.

Larger OpenAI models take tools only there. Plain answers work the same in both APIs, so they keep
the chat completions path of the parent class. Nothing is stored at OpenAI (`store=False`), so each
round sends the model's earlier output back, with its encrypted reasoning.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

from tenacity import retry

from engine.providers.base import (
    LlmMessage,
    ToolCall,
    ToolChoice,
    ToolSpec,
    TurnEvent,
    TurnNativeState,
    TurnTextChunk,
    TurnToolCall,
)
from engine.providers.cancellation import cancellable_stream
from engine.providers.openai_compat import _RETRY, OpenAICompatLLM, _usage_call

log = logging.getLogger(__name__)


class OpenAIResponsesLLM(OpenAICompatLLM):
    def _tool_request(
        self, system: str, messages: list[LlmMessage], tools: list[ToolSpec], choice: ToolChoice
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": self.model,
            "instructions": system,
            "input": _to_input(messages),
            "store": False,
            "include": ["reasoning.encrypted_content"],
        }
        if self.reasoning:
            request["reasoning"] = {"effort": self.reasoning}
        if tools:
            request["tools"] = [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters_schema,
                    # Strict mode would need every parameter to be required.
                    "strict": False,
                }
                for tool in tools
            ]
            request["tool_choice"] = choice
        return request

    @retry(**_RETRY)
    def generate_with_tools(
        self, system: str, messages: list[LlmMessage], tools: list[ToolSpec]
    ) -> tuple[str | None, list[ToolCall]]:
        with _usage_call(self) as usage:
            response = self._client.responses.create(
                **self._tool_request(system, messages, tools, "auto")
            )
            usage.openai_response(response.usage)
            _raise_if_failed(response)
            calls = _tool_calls(response.output)
            return (None, calls) if calls else (response.output_text, [])

    def generate_with_tools_stream(
        self,
        system: str,
        messages: list[LlmMessage],
        tools: list[ToolSpec],
        thinking: bool = False,  # noqa: ARG002 - the effort comes from the list of models
        tool_choice: ToolChoice = "auto",
    ) -> Iterator[TurnEvent]:
        final = None
        with _usage_call(self) as usage:
            stream = self._client.responses.create(
                **self._tool_request(system, messages, tools, tool_choice), stream=True
            )
            for event in cancellable_stream(stream):
                if event.type == "response.output_text.delta":
                    yield TurnTextChunk(text=event.delta)
                elif event.type == "error":
                    raise RuntimeError(f"OpenAI stopped the answer: {event.code}")
                elif event.type in (
                    "response.completed",
                    "response.incomplete",
                    "response.failed",
                ):
                    final = event.response
                    usage.openai_response(final.usage)
                    _raise_if_failed(final)
        if final is None:
            raise RuntimeError("OpenAI ended the answer too early")
        for call in _tool_calls(final.output):
            yield TurnToolCall(call=call)
        yield TurnNativeState(
            state=[item.model_dump(mode="json", exclude_none=True) for item in final.output]
        )


def _raise_if_failed(response: Any) -> None:
    if response.status == "failed":
        code = response.error.code if response.error else "unknown"
        raise RuntimeError(f"OpenAI could not answer: {code}")


def _tool_calls(output: list[Any]) -> list[ToolCall]:
    calls = []
    for item in output:
        if item.type != "function_call":
            continue
        try:
            arguments = json.loads(item.arguments or "{}")
        except json.JSONDecodeError:
            # Every call needs a result in the next round, so it is not dropped.
            log.warning("openai_responses: tool call %r has malformed args", item.name)
            arguments = {}
        calls.append(ToolCall(id=item.call_id, name=item.name, arguments=arguments))
    return calls


def _to_input(messages: list[LlmMessage]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": message.tool_call_id or "",
                    "output": message.content,
                }
            )
        elif message.role == "assistant" and isinstance(message.provider_state, list):
            # The model's own turn. Its reasoning has to come back unchanged.
            items.extend(message.provider_state)
        else:
            if message.content:
                items.append({"role": message.role, "content": message.content})
            items.extend(
                {
                    "type": "function_call",
                    "call_id": call.id,
                    "name": call.name,
                    "arguments": json.dumps(call.arguments),
                }
                for call in message.tool_calls
            )
    return items
