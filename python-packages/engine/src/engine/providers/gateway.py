"""Request-scoped attribution for optional OpenAI-compatible gateways.

Context lives outside cached provider clients so concurrent projects never share
attribution. No prompts, filenames, email addresses, or credentials go in headers.
"""

from __future__ import annotations

from uuid import uuid4

from engine.config import get_settings
from engine.logging import current_trace_context
from engine.providers.gateway_litellm import attribution_headers as litellm_attribution_headers
from engine.providers.usage_context import current_usage_context, usage_context

# Compatibility for the existing API/worker call sites and external gateway tests.
gateway_context = usage_context


def gateway_headers(default_operation: str) -> dict[str, str]:
    settings = get_settings()
    if not settings.llm_gateway or settings.llm_gateway_adapter == "openai_compat":
        return {}
    project_id, operation = current_usage_context()
    metadata = {
        "application": "tride",
        "operation": operation or default_operation,
        "request_id": str(uuid4()),
    }
    if project_id:
        metadata["project_id"] = str(project_id)
    trace_id = current_trace_context().trace_id
    if trace_id:
        metadata["trace_id"] = trace_id
    return litellm_attribution_headers(metadata)
