from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.auth.cookie import current_user
from api.main import create_app
from api.dependencies import (
    get_usage_service,
)
from api.repositories.usage_repository import UsageRepository
from api.routers.admin import router
from api.services.usage_service import UsageService
from engine.dto import UserDTO
from engine.models import ModelUsage, Project


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    ModelUsage.__table__.create(engine)
    Project.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _record(session, project_id, **overrides):
    values = dict(
        project_id=project_id,
        operation="chat.plan",
        provider="gemini",
        model="test-model",
        route="direct",
        kind="generation",
        started_at=datetime.now(timezone.utc),
        duration_ms=1000,
        status="success",
        total_tokens=120,
        input_tokens=100,
        output_tokens=20,
        estimated_cost_usd=Decimal("0.0001234567"),
    )
    values.update(overrides)
    session.add(ModelUsage(**values))
    session.commit()


def test_aggregation_scopes_project_and_time_with_inclusive_start_exclusive_end(session):
    project = uuid4()
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=7)
    for timestamp in (start - timedelta(seconds=1), start, end - timedelta(seconds=1), end):
        _record(session, project, started_at=timestamp)
    _record(session, uuid4(), started_at=start)
    _record(session, None, started_at=start)

    rows = UsageRepository(session).aggregate(project, start, end)

    assert len(rows) == 1
    assert rows[0]["request_count"] == 2
    assert rows[0]["total_tokens"] == 240


def test_summary_preserves_unknowns_zero_cost_and_weighted_latency(session):
    project = uuid4()
    _record(session, project)
    _record(
        session,
        project,
        status="error",
        total_tokens=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=None,
        duration_ms=3000,
    )
    _record(
        session,
        project,
        model="embedding-model",
        kind="embedding",
        total_tokens=0,
        input_tokens=0,
        output_tokens=0,
        estimated_cost_usd=Decimal("0"),
        duration_ms=200,
    )
    _record(
        session,
        project,
        route="gateway",
        model="unpriced",
        status="cancelled",
        total_tokens=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=None,
        duration_ms=800,
    )
    _record(session, project, started_at=datetime.now(timezone.utc) - timedelta(days=31))
    _record(session, uuid4())

    result = UsageService(session).get(project, 30)

    assert result.totals.request_count == 4
    assert result.totals.successful_count == 2
    assert result.totals.failed_count == result.totals.cancelled_count == 1
    assert result.totals.usage_available_count == result.totals.cost_available_count == 2
    assert result.totals.total_tokens == 120
    assert result.totals.input_tokens == 100
    assert result.totals.output_tokens == 20
    assert result.totals.estimated_cost_usd == Decimal("0.0001234567")
    assert result.totals.avg_latency_ms == 1250
    assert len(result.models) == 3
    unknown = next(row for row in result.models if row.model == "unpriced")
    assert unknown.total_tokens is None and unknown.estimated_cost_usd is None
    zero = next(row for row in result.models if row.kind == "embedding")
    assert zero.total_tokens == 0 and zero.estimated_cost_usd == 0


def test_empty_summary_has_no_invented_usage_or_cost(session):
    result = UsageService(session).get(uuid4(), 7)
    assert result.models == []
    assert result.totals.request_count == 0
    assert result.totals.total_tokens is None
    assert result.totals.estimated_cost_usd is None
    assert result.totals.avg_latency_ms is None
    assert result.period_end - result.period_start == timedelta(days=7)
    assert result.activities == []


def test_activity_groups_preserve_attempts_partial_costs_and_model_totals(session):
    project = uuid4()
    _record(session, project, operation="chat.plan", duration_ms=1000)
    _record(
        session,
        project,
        operation="chat.synthesize",
        status="error",
        duration_ms=3000,
        total_tokens=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=None,
    )
    _record(session, project, operation="document.summarize", duration_ms=500)
    _record(
        session,
        project,
        operation="document.embed",
        kind="embedding",
        model="embed-model",
        duration_ms=2000,
        total_tokens=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=None,
    )
    _record(session, project, operation="project.brief", duration_ms=1500)
    _record(
        session,
        project,
        operation="chat.future",
        status="cancelled",
        duration_ms=1000,
        total_tokens=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=None,
    )

    report = UsageService(session).get(project, 7)
    groups = {item.activity: item for item in report.activities}
    assert {name: item.request_count for name, item in groups.items()} == {
        "answer_generation": 1,
        "answer_planning": 1,
        "document_embeddings": 1,
        "document_summaries": 1,
        "project_introductions": 1,
        "other": 1,
    }
    assert groups["answer_generation"].failed_count == 1
    assert groups["answer_generation"].estimated_cost_usd is None
    assert groups["document_embeddings"].estimated_cost_usd is None
    assert groups["other"].cancelled_count == 1
    assert groups["answer_planning"].avg_latency_ms == 1000
    assert groups["document_embeddings"].avg_latency_ms == 2000
    assert groups["document_summaries"].avg_latency_ms == 500
    assert report.totals.cost_missing_usage_count == 1
    assert report.totals.cost_missing_pricing_count == 0
    assert report.totals.cost_failed_request_count == 2
    assert sum(item.request_count for item in report.activities) == report.totals.request_count == 6
    assert (
        sum(item.cost_available_count for item in report.activities)
        == report.totals.cost_available_count
        == 3
    )
    assert (
        sum(
            item.estimated_cost_usd
            for item in report.activities
            if item.estimated_cost_usd is not None
        )
        == report.totals.estimated_cost_usd
        == Decimal("0.0003703701")
    )
    assert len(report.models) == 2
    shared = next(item for item in report.models if item.model == "test-model")
    assert shared.request_count == 5
    assert shared.avg_latency_ms == 1400
    assert shared.total_tokens == 360
    assert shared.usage_available_count == 3


@pytest.mark.parametrize(
    "operation, activity",
    [
        ("search.embed", "search_embeddings"),
        ("search.rewrite", "search_rewrite"),
        ("search.answer", "answer_generation"),
    ],
)
def test_search_requests_have_separate_activities(session, operation, activity):
    project = uuid4()
    _record(session, project, operation=operation)
    report = UsageService(session).get(project, 7)
    assert report.activities[0].request_count == 1
    assert report.activities[0].activity == activity
    assert len(report.activities) == 1


def test_admin_default_includes_all_projects_and_unattributed_usage(session):
    first, second = uuid4(), uuid4()
    for project in (first, second, None):
        _record(session, project)
    with TestClient(_app(session)) as client:
        response = client.get("/v1/admin/usage?days=7")
        assert response.status_code == 200
        data = response.json()
        assert data["totals"]["request_count"] == 3
        assert data["totals"]["estimated_cost_usd"] == "0.0003703701"
        assert "trace_id" not in str(data)
        assert "error_type" not in str(data)
        filtered = client.get(f"/v1/admin/usage?project_id={first}").json()
        assert filtered["totals"]["request_count"] == 1
        unattributed = client.get("/v1/admin/usage?unattributed=true").json()
        assert unattributed["totals"]["request_count"] == 1
        assert (
            client.get(f"/v1/admin/usage?project_id={uuid4()}").json()["totals"]["request_count"]
            == 0
        )


def test_missing_cost_reasons_are_disjoint_and_preserve_known_zero(session):
    project = uuid4()
    _record(session, project, estimated_cost_usd=None)
    _record(session, project, input_tokens=None, total_tokens=None, estimated_cost_usd=None)
    _record(session, project, status="error", estimated_cost_usd=None)
    _record(
        session,
        project,
        status="cancelled",
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        estimated_cost_usd=None,
    )
    _record(
        session,
        project,
        input_tokens=0,
        output_tokens=0,
        total_tokens=0,
        estimated_cost_usd=Decimal("0"),
    )

    report = UsageService(session).get(project, 7)
    for metrics in (report.totals, report.models[0], report.activities[0]):
        assert metrics.request_count == 5
        assert metrics.estimated_cost_usd == 0
        assert metrics.cost_available_count == 1
        assert metrics.cost_missing_usage_count == 1
        assert metrics.cost_missing_pricing_count == 1
        assert metrics.cost_failed_request_count == 2
        assert metrics.usage_available_count == 3


@pytest.mark.parametrize("query", ["days=0", "days=91", "days=invalid", "project_id=invalid"])
def test_route_rejects_invalid_filters(session, query):
    with TestClient(_app(session)) as client:
        assert client.get(f"/v1/admin/usage?{query}").status_code == 422
        assert (
            client.get(f"/v1/admin/usage?project_id={uuid4()}&unattributed=true").status_code == 422
        )


def test_non_admin_cannot_read_usage_or_project_choices(session):
    app = _app(session, is_admin=False)
    with TestClient(app) as client:
        for path in (
            "/v1/admin/usage",
            f"/v1/admin/usage?project_id={uuid4()}",
            "/v1/admin/usage/projects",
        ):
            assert client.get(path).status_code == 403
        app.dependency_overrides.pop(current_user)
        assert client.get("/v1/admin/usage").status_code == 401
        assert client.get("/v1/admin/usage/projects").status_code == 401


def test_admin_project_choices_include_projects_without_membership(session):
    projects = [
        Project(id=uuid4(), name=name, slug=name.lower(), created_by_user_id=uuid4())
        for name in ("Zulu", "Alpha")
    ]
    session.add_all(projects)
    session.commit()
    with TestClient(_app(session)) as client:
        response = client.get("/v1/admin/usage/projects")
    assert response.status_code == 200
    assert response.json() == [{"id": str(p.id), "name": p.name} for p in reversed(projects)]


def test_admin_access_is_rechecked_on_each_request(session):
    app = _app(session)
    with TestClient(app) as client:
        assert client.get("/v1/admin/usage").status_code == 200
        user = app.dependency_overrides[current_user]()
        user.is_admin = False
        assert client.get("/v1/admin/usage").status_code == 403


def test_project_usage_endpoint_is_not_exposed():
    paths = create_app().openapi()["paths"]
    assert "/v1/projects/{project_id}/usage" not in paths
    assert "/v1/admin/usage" in paths


def _app(session, is_admin=True):
    user = UserDTO(
        id=uuid4(),
        email="usage@example.com",
        name=None,
        is_admin=is_admin,
        created_at=datetime.now(timezone.utc),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[current_user] = lambda: user
    app.dependency_overrides[get_usage_service] = lambda: UsageService(session)
    return app


def test_loop_research_counts_as_answer_planning():
    from api.services.usage_service import _activity

    assert _activity("chat.orchestrate") == "answer_planning"
    assert _activity("chat.plan") == "answer_planning"
    assert _activity("chat.check_citations") == "citation_checks"


def test_the_report_loads_with_every_operation(session):
    """An activity missing from the answer's types would break the whole page."""
    from api.services.usage_service import _ACTIVITIES

    for operation in [*_ACTIVITIES, "something.new"]:
        _record(session, None, operation=operation)

    with TestClient(_app(session)) as client:
        response = client.get("/v1/admin/usage")

    assert response.status_code == 200
    shown = {item["activity"] for item in response.json()["activities"]}
    assert shown == {*_ACTIVITIES.values(), "other"}


def test_a_refused_model_does_not_change_the_status(session):
    now = datetime.now(timezone.utc)
    _record(session, None, model="in-use", started_at=now - timedelta(minutes=5))
    for minute in range(1, 5):
        _record(
            session,
            None,
            model="refused",
            operation="model.check",
            status="error",
            error_status=403,
            started_at=now - timedelta(minutes=minute),
        )
    (state,) = UsageService(session).model_states()
    assert (state.model, state.failing, state.failures) == ("in-use", False, 0)
    _record(session, None, model="new", operation="model.check", started_at=now)
    assert UsageService(session).model_states()[0].model == "new"
