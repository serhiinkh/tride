"""HTTP client for the remote Docling parse service.

Called by IngestionService when `settings.parse_service_url` is set (cloud).
Falls back to in-process `parse_and_chunk` when the setting is empty (local dev).

Auth: GCP OIDC — Cloud Run validates the token; no app-level auth on the
parse service side. Token minting reuses the same lazy-import pattern from
`engine.providers.openai_compat`.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx

from engine.ingestion.docling_pipeline import DocumentTooLargeError, ParsedChunk

log = logging.getLogger(__name__)


def parse_and_chunk_remote(
    *,
    storage_key: str,
    filename: str,
    chunking_strategy: dict | None,
    service_url: str,
) -> list[ParsedChunk]:
    """Call the remote parse service and return chunks.

    The parse service fetches the file from GCS itself using the storage_key,
    so the caller does not need to read the raw bytes.

    Raises:
        DocumentTooLargeError: forwarded from the service's 422 response.
        httpx.HTTPStatusError: on other non-2xx responses.
    """
    audience = _audience(service_url)
    headers = {"Authorization": f"Bearer {_oidc_token(audience)}"}

    payload = {
        "storage_key": storage_key,
        "filename": filename,
        "chunking_strategy": chunking_strategy,
    }

    with httpx.Client(timeout=600) as client:
        resp = client.post(f"{service_url}/parse", json=payload, headers=headers)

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
