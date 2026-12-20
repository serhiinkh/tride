from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from api.routers.internal import _trace_context_from_attributes
from engine.config import get_settings


def test_trace_context_from_pubsub_attributes() -> None:
    context = _trace_context_from_attributes(
        {
            "trace_id": "105445aa7843bc8bf206b12000100000",
            "span_id": "42",
            "trace_sampled": "true",
        }
    )

    assert context == {
        "trace_id": "105445aa7843bc8bf206b12000100000",
        "span_id": "42",
        "sampled": True,
    }


def _post_empty_job(monkeypatch: pytest.MonkeyPatch, internal_jobs_only: bool):
    patched = get_settings().model_copy(update={"internal_jobs_only": internal_jobs_only})
    monkeypatch.setattr(api_main, "settings", patched)
    app = api_main.create_app()
    with TestClient(app) as client:
        return app, client.post("/_internal/jobs", json={})


def test_public_api_does_not_mount_internal_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    app, response = _post_empty_job(monkeypatch, internal_jobs_only=False)

    assert "missing pubsub message" not in response.text
    assert "/v1/auth/login" in app.openapi()["paths"]


def test_worker_mode_mounts_internal_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    app, response = _post_empty_job(monkeypatch, internal_jobs_only=True)

    assert response.status_code == 400
    assert "missing pubsub message" in response.text
    assert "/v1/auth/login" not in app.openapi()["paths"]
