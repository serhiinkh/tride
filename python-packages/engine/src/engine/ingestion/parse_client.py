"""HTTP client for the remote Docling parse service.

Called by IngestionService. `PARSE_SERVICE_URL` is required for ingestion.

Auth: local HTTP parse URLs are unauthenticated. HTTPS parse URLs use GCP OIDC
so Cloud Run can validate the token before requests reach the service.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx

from engine.ingestion.docling_pipeline import DocumentTooLargeError, ParsedChunk
from engine.logging import trace_context_header

log = logging.getLogger(__name__)


def parse_and_chunk_remote(
    *,
    storage_key: str,
    filename: str,
    chunking_strategy: dict | None,
    service_url: str,
) -> list[ParsedChunk]:
    """Call the remote parse service and return chunks.

    The parse service fetches the file from configured storage using the
    storage_key, so the caller does not need to read the raw bytes.

    Raises:
        DocumentTooLargeError: forwarded from the service's 422 response.
        httpx.HTTPStatusError: on other non-2xx responses.
    """
    payload = {
        "storage_key": storage_key,
        "filename": filename,
        "chunking_strategy": chunking_strategy,
    }

    with httpx.Client(timeout=600) as client:
        resp = client.post(f"{service_url}/parse", json=payload, headers=_headers(service_url))

    if resp.status_code == 422:
        detail = resp.json().get("detail", {})
        raise DocumentTooLargeError(
            word_count=detail.get("word_count", 0),
            limit=detail.get("limit", 0),
        )

    resp.raise_for_status()
    data = resp.json()
    return [
        ParsedChunk(
            ordinal=c["ordinal"],
            content=c["content"],
            page_no=c.get("page_no"),
            token_count=c.get("token_count"),
        )
        for c in data["chunks"]
    ]


def _audience(service_url: str) -> str:
    parsed = urlparse(service_url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _headers(service_url: str) -> dict[str, str]:
    headers = _auth_headers(service_url)
    trace_header = trace_context_header()
    if trace_header:
        headers["X-Cloud-Trace-Context"] = trace_header
    return headers


def _auth_headers(service_url: str) -> dict[str, str]:
    parsed = urlparse(service_url)
    if parsed.scheme != "https":
        return {}
    return {"Authorization": f"Bearer {_oidc_token(_audience(service_url))}"}


def _oidc_token(audience: str) -> str:
    """Mint a GCP OIDC identity token for *audience*.

    Lazily imports google-auth so local dev (no GCP metadata server) never
    pays the import cost. On Cloud Run the metadata server is always present.
    Falls back gracefully to an empty string if token fetch fails (callers
    will get a 401 from Cloud Run IAM, which surfaces as a non-2xx error).
    """
    try:
        from google.auth.transport.requests import Request as _GARequest  # lazy: cloud-only
        from google.oauth2 import id_token as _id_token  # lazy: cloud-only

        return _id_token.fetch_id_token(_GARequest(), audience)
    except Exception:
        log.exception("parse_client: failed to fetch OIDC token for %s", audience)
        return ""
