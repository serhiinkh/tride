"""End-to-end smoke: upload → attach → ingest → search.

Requires both the API (`make dev`) and the worker (`make worker`) to be
running, since ingestion is a worker-side job.
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

INGEST_TIMEOUT_SECONDS = 90
POLL_INTERVAL_SECONDS = 1.0


def test_full_ingestion_flow(client: httpx.Client, tmp_path: Path) -> None:
    # 1. Upload a tiny text file
    sample = b"Photosynthesis is the process plants use to convert sunlight into chemical energy."
    fp = tmp_path / "smoke.txt"
    fp.write_bytes(sample)

    with fp.open("rb") as f:
        r = client.post("/v1/files", files={"file": ("smoke.txt", f, "text/plain")})
    assert r.status_code == 201, r.text
    file_id = r.json()["id"]

    # 2. Create a vector store
    r = client.post("/v1/vector_stores", json={"name": "smoke-store"})
    assert r.status_code == 201, r.text
    store_id = r.json()["id"]

    # 3. Attach (kicks off ingest_job on the worker)
    r = client.post(
        f"/v1/vector_stores/{store_id}/files",
        json={"file_id": file_id, "chunking_strategy": {"type": "docling"}},
    )
    assert r.status_code == 202, r.text
    vsf_id = r.json()["id"]

    # 4. Poll until ingestion completes (or fails)
    deadline = time.time() + INGEST_TIMEOUT_SECONDS
    status = "in_progress"
    while time.time() < deadline:
        r = client.get(f"/v1/vector_stores/{store_id}/files/{vsf_id}")
        r.raise_for_status()
        status = r.json()["status"]
        if status in ("completed", "failed"):
            break
        time.sleep(POLL_INTERVAL_SECONDS)

    if status != "completed":
        pytest.fail(
            f"ingestion did not complete within {INGEST_TIMEOUT_SECONDS}s "
            f"(status={status}). Is the worker running? See `make worker`."
        )

    # 5. Search returns at least one hit and the content matches
    r = client.post(
        "/v1/search",
        json={
            "vector_store_ids": [store_id],
            "query": "photosynthesis",
            "top_k": 3,
        },
    )
    assert r.status_code == 200, r.text
    hits = r.json()["hits"]
    assert hits, "search returned no hits for ingested content"
    assert "photosynthesis" in hits[0]["content"].lower()

    # 6. Cleanup (best-effort; ignore failures so the test doesn't mask the real result)
    client.delete(f"/v1/vector_stores/{store_id}/files/{vsf_id}")
    client.delete(f"/v1/files/{file_id}")
    client.delete(f"/v1/vector_stores/{store_id}")
