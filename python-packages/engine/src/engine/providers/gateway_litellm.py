"""LiteLLM's documented attribution and content-redaction headers.

Used only when LLM_GATEWAY_ADAPTER=litellm. Standard OpenAI-compatible
connections do not receive these gateway-specific headers.
"""

import json


def attribution_headers(metadata: dict[str, str]) -> dict[str, str]:
    return {
        "x-litellm-spend-logs-metadata": json.dumps(metadata),
        "x-litellm-tags": ",".join(
            f"{key}:{value}"
            for key, value in metadata.items()
            if key in {"application", "operation", "project_id"}
        ),
        "x-litellm-enable-message-redaction": "true",
    }
