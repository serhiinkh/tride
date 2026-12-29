"""Pub/Sub push handler — only mounted on the worker service.

Cloud Run is configured with `--no-allow-unauthenticated`, and the Pub/Sub
push subscription invokes this endpoint with an OIDC token signed for the
worker SA. Cloud Run validates the token before the request reaches us, so
this handler trusts that any request that arrives is authentic.
"""

import base64
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from engine.logging import bind_trace_context, clear_trace_context, trace_context_from_dict
from engine.queues.runner import run_delivered
from engine.ingestion import handlers  # noqa: F401  -- registers task handlers

log = logging.getLogger(__name__)

router = APIRouter(prefix="/_internal", tags=["internal"], include_in_schema=False)


@router.post("/jobs", status_code=status.HTTP_204_NO_CONTENT)
async def pubsub_push(request: Request):
    body = await request.json()
    msg = body.get("message")
    if not msg or "data" not in msg or "messageId" not in msg:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing pubsub message")

    try:
        decoded = base64.b64decode(msg["data"]).decode("utf-8")
        payload = json.loads(decoded)
        task_name = payload["task"]
        task_payload = payload.get("payload", {})
        trace_context = trace_context_from_dict(
            payload.get("trace_context") or _trace_context_from_attributes(msg.get("attributes"))
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        # Another try cannot help, so Pub/Sub must not send it again.
        log.exception("dropped a job that cannot be read")
        return

    try:
        bind_trace_context(trace_context)
        # Both are the same for every delivery of a message.
        done = run_delivered(payload.get("id") or msg["messageId"], task_name, task_payload)
    finally:
        clear_trace_context()
    if not done:
        # Pub/Sub sends it again, with its own growing pauses (`retry_policy` in Terraform).
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "task failed")


def _trace_context_from_attributes(attributes: Any) -> dict[str, Any] | None:
    if not isinstance(attributes, dict):
        return None

    sampled = attributes.get("trace_sampled")
    return {
        "trace_id": attributes.get("trace_id") or attributes.get("traceId"),
        "span_id": attributes.get("span_id") or attributes.get("spanId"),
        "sampled": _parse_bool(sampled),
    }


def _parse_bool(value: Any) -> bool | None:
    if value in ("true", "1", "True", True):
        return True
    if value in ("false", "0", "False", False):
        return False
    return None
