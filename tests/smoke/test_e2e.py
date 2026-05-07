"""End-to-end smoke: create project → upload file → poll until ingested → search.

Requires both the API (`make dev`) and the worker (`make worker`).
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

INGEST_TIMEOUT_SECONDS = 90
POLL_INTERVAL_SECONDS = 1.0


def test_full_ingestion_flow(
    admin_session: httpx.Client, admin_project: str, tmp_path: Path
) -> None:
    project_id = admin_project

    # 1. Upload a tiny text file (combined upload+attach)
    sample = b"Photosynthesis is the process plants use to convert sunlight into chemical energy."
    fp = tmp_path / "smoke.txt"
    fp.write_bytes(sample)

    with fp.open("rb") as f:
        r = admin_session.post(
            f"/v1/projects/{project_id}/files",
            files={"file": ("smoke.txt", f, "text/plain")},
            data={"chunking_strategy": '{"type":"docling"}'},
        )
    assert r.status_code == 201, r.text
    body = r.json()
    file_id = body["id"]
    assert len(body["attachments"]) == 1, "expected 1 attachment for the default store"
    attachment_id = body["attachments"][0]["id"]

    # 2. Poll until ingestion completes
    deadline = time.time() + INGEST_TIMEOUT_SECONDS
    status = "in_progress"
    while time.time() < deadline:
        r = admin_session.get(f"/v1/projects/{project_id}/files/{file_id}")
        r.raise_for_status()
        body = r.json()
        attachment = next(a for a in body["attachments"] if a["id"] == attachment_id)
        status = attachment["status"]
        if status in ("completed", "failed"):
            break
        time.sleep(POLL_INTERVAL_SECONDS)

    if status != "completed":
        pytest.fail(
            f"ingestion did not complete within {INGEST_TIMEOUT_SECONDS}s "
            f"(status={status}). Is the worker running?"
        )

    # 3. Search returns at least one hit
    r = admin_session.post(
        f"/v1/projects/{project_id}/search",
        json={"query": "photosynthesis", "top_k": 3},
    )
    assert r.status_code == 200, r.text
    hits = r.json()["hits"]
    assert hits, "search returned no hits for ingested content"
    assert "photosynthesis" in hits[0]["content"].lower()

    # 4. LLM query returns an answer
    r = admin_session.post(
        f"/v1/projects/{project_id}/query",
        json={"query": "What is photosynthesis?", "hits": hits, "include_prompt": False},
    )
    assert r.status_code == 200, r.text
    assert "answer" in r.json()

    # 5. Chunk-context endpoint: ?around_chunk_id returns the cited chunk + neighbours
    cited_chunk_id = hits[0]["chunk_id"]
    r = admin_session.get(
        f"/v1/projects/{project_id}/files/{file_id}/chunks",
        params={"around_chunk_id": cited_chunk_id, "window": 1},
    )
    assert r.status_code == 200, r.text
    context = r.json()
    assert any(c["id"] == cited_chunk_id for c in context), "anchor missing from context"
    # Returned chunks are contiguous in ordinal (no gaps).
    ordinals = sorted(c["ordinal"] for c in context)
    assert ordinals == list(range(ordinals[0], ordinals[-1] + 1))
