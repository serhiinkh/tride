from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from api.routers import internal
from api.routers.internal import _trace_context_from_attributes
from engine.config import Settings, get_settings
from engine.queues.runner import GAVE_UP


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


@pytest.mark.parametrize(("done", "status"), [(True, 204), (False, 500)])
def test_pubsub_sends_a_job_again_only_when_it_needs_another_try(
    monkeypatch: pytest.MonkeyPatch, done: bool, status: int
) -> None:
    jobs = []
    monkeypatch.setattr(internal, "run_delivered", lambda *job: jobs.append(job) or done)

    response = _post_job(monkeypatch, {"task": "ingest_job", "payload": {"a": 1}})

    assert response.status_code == status
    assert jobs == [("m-1", "ingest_job", {"a": 1})]


def test_a_saved_job_keeps_its_own_id(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = []
    monkeypatch.setattr(internal, "run_delivered", lambda *job: jobs.append(job) or True)

    _post_job(monkeypatch, {"id": "saved", "task": "ingest_job", "payload": {}})

    assert jobs == [("saved", "ingest_job", {})]


@pytest.mark.parametrize("job", [{"payload": {}}, ["ingest_job"]])
def test_a_job_that_cannot_be_read_is_not_sent_again(monkeypatch, job) -> None:
    monkeypatch.setattr(internal, "run_delivered", lambda *_: pytest.fail("must not run"))

    assert _post_job(monkeypatch, job).status_code == 204


def test_the_alert_looks_for_the_logged_text() -> None:
    alerts = Path(__file__).parents[2] / "infra/terraform/environments/dev/alerts.tf"

    assert f'jsonPayload.message:"{GAVE_UP}"' in alerts.read_text()


def _post_job(monkeypatch: pytest.MonkeyPatch, job):
    patched = get_settings().model_copy(update={"internal_jobs_only": True})
    monkeypatch.setattr(api_main, "settings", patched)
    data = base64.b64encode(json.dumps(job).encode()).decode()
    with TestClient(api_main.create_app()) as client:
        return client.post("/_internal/jobs", json={"message": {"messageId": "m-1", "data": data}})


def test_settings_from_before_the_job_table_still_work() -> None:
    assert Settings(queue_backend="redis").queue_backend == "postgres"
