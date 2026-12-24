from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from api.dto import FileDTO, StoreFileDTO
from api.services.project_brief_service import (
    ProjectBriefService,
    _fingerprint,
    _parse_response,
    _ready_files,
)
from engine.providers.usage_context import current_usage_context

GOOD_RESPONSE = (
    '{"title": "Payments ledger and retry decisions",'
    ' "overview": "Payments platform docs. Covers the ledger service and Q3 decisions.",'
    ' "questions": ["How does the ledger reconcile payouts?",'
    ' "What did the team decide about retries?",'
    ' "Which endpoints need idempotency keys?"]}'
)


def test_empty_project_skips_generation() -> None:
    service, llm, briefs, _ = _service([])

    brief = service.get(uuid4())

    assert brief.status == "empty"
    assert brief.file_count == 0
    assert llm.calls == 0
    assert briefs.upserts == []


def test_files_without_summaries_are_pending() -> None:
    project_id = uuid4()
    service, llm, _, _ = _service(
        [_file(project_id, status="in_progress", summary=None, label=None)]
    )

    brief = service.get(project_id)

    assert brief.status == "pending"
    assert brief.file_count == 1
    assert brief.ready_file_count == 0
    assert llm.calls == 0


def test_generates_and_stores_brief_then_reuses_it() -> None:
    project_id = uuid4()
    files = [
        _file(project_id, label="Meeting Notes", summary="Q3 retry decision."),
        _file(project_id, label="Meeting Notes", summary="Q2 planning."),
        _file(project_id, label="System Architecture", summary="Ledger design."),
    ]
    service, llm, briefs, session = _service(files)

    first = service.get(project_id)

    assert first.status == "ready"
    assert first.overview.startswith("Payments platform docs.")
    assert first.title == "Payments ledger and retry decisions"
    assert len(first.questions) == 3
    assert [(item.label, item.count) for item in first.labels] == [
        ("Meeting Notes", 2),
        ("System Architecture", 1),
    ]
    assert llm.calls == 1
    assert llm.contexts == [(project_id, "project.brief")]
    assert current_usage_context() == (None, "")
    assert len(briefs.upserts) == 1
    assert session.commits == 1

    second = service.get(project_id)

    assert second.status == "ready"
    assert second.title == first.title
    assert second.questions == first.questions
    assert llm.calls == 1


def test_changed_summary_regenerates() -> None:
    project_id = uuid4()
    files = [_file(project_id, summary="Original.")]
    service, llm, _, _ = _service(files)
    service.get(project_id)

    files[0].attachments[0].summary = "Rewritten after re-ingest."
    service.get(project_id)

    assert llm.calls == 2


def test_failure_returns_previous_brief_marked_stale() -> None:
    project_id = uuid4()
    files = [_file(project_id, summary="Original.")]
    service, llm, _, _ = _service(files)
    service.get(project_id)

    files[0].attachments[0].summary = "Changed."
    llm.response = "not json"
    brief = service.get(project_id)

    assert brief.status == "ready"
    assert brief.stale is True
    assert brief.title == "Payments ledger and retry decisions"
    assert brief.overview.startswith("Payments platform docs.")


def test_failure_without_previous_brief_is_unavailable() -> None:
    project_id = uuid4()
    service, llm, briefs, _ = _service([_file(project_id)])
    llm.response = ""

    brief = service.get(project_id)

    assert brief.status == "unavailable"
    assert brief.ready_file_count == 1
    assert briefs.upserts == []


def test_archived_files_are_ignored() -> None:
    project_id = uuid4()
    service, llm, _, _ = _service(
        [_file(project_id, archived_at=datetime(2026, 1, 1, tzinfo=timezone.utc))]
    )

    assert service.get(project_id).status == "empty"
    assert llm.calls == 0


def test_parse_applies_writing_rules_and_limits() -> None:
    raw = (
        "```json\n"
        '{"overview": "Docs for the ledger \u2014 payouts; retries.",'
        ' "questions": ["How do payouts work", "How do payouts work",'
        ' "What is the retry policy?", "Who owns billing?", "Extra one?"]}\n'
        "```"
    )

    title, overview, questions = _parse_response(raw)

    assert title is None
    assert overview == "Docs for the ledger, payouts, retries."
    assert questions == [
        "How do payouts work?",
        "What is the retry policy?",
        "Who owns billing?",
    ]


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "no json here",
        '{"overview": "", "questions": ["Q?"]}',
        '{"overview": "X", "questions": []}',
    ],
)
def test_parse_rejects_unusable_output(raw: str) -> None:
    with pytest.raises(ValueError):
        _parse_response(raw)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Orion pilot launch and support rules", "Orion pilot launch and support rules"),
        ("  'Orion pilot \u2014 launch rules.' ", "Orion pilot, launch rules"),
        ("", None),
        (None, None),
        (["Orion"], None),
        ("Orion " * 20, None),
    ],
)
def test_title_is_cleaned_and_never_fails_the_brief(value: object, expected: str | None) -> None:
    raw = json.dumps({"title": value, "overview": "X.", "questions": ["Q?"]})

    assert _parse_response(raw) == (expected, "X.", ["Q?"])


def test_brief_saved_without_title_is_reused_as_is() -> None:
    project_id = uuid4()
    service, llm, briefs, _ = _service([_file(project_id)])
    service.get(project_id)
    briefs.row.title = None

    brief = service.get(project_id)

    assert brief.status == "ready"
    assert brief.title is None
    assert llm.calls == 1


def test_fingerprint_ignores_listing_order() -> None:
    project_id = uuid4()
    files = [_file(project_id, summary="A."), _file(project_id, summary="B.")]

    forward = _fingerprint(_ready_files(files))
    backward = _fingerprint(_ready_files(list(reversed(files))))

    assert forward == backward


# --- fakes ---


def _service(files: list[FileDTO]):
    service = ProjectBriefService.__new__(ProjectBriefService)
    session = FakeSession()
    llm = FakeLLM()
    briefs = FakeBriefRepository()
    service._session = session
    service._files = FakeFileService(files)
    service._briefs = briefs
    service._llm = llm
    return service, llm, briefs, session


class FakeFileService:
    def __init__(self, files: list[FileDTO]) -> None:
        self._files = files

    def list(self, project_id: UUID, *, active_only: bool = False) -> list[FileDTO]:
        assert active_only is True
        return self._files


class FakeLLM:
    def __init__(self) -> None:
        self.calls = 0
        self.contexts: list[tuple[UUID | None, str]] = []
        self.response = GOOD_RESPONSE

    def generate(self, system: str, user: str) -> str:
        self.calls += 1
        self.contexts.append(current_usage_context())
        assert "Documents (" in user
        return self.response


class FakeBriefRepository:
    def __init__(self) -> None:
        self.row: SimpleNamespace | None = None
        self.upserts: list[dict] = []

    def get(self, project_id: UUID) -> SimpleNamespace | None:
        return self.row

    def upsert(self, project_id: UUID, **values) -> None:
        self.upserts.append(values)
        self.row = SimpleNamespace(
            project_id=project_id,
            generated_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            **values,
        )


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1


def _file(
    project_id: UUID,
    *,
    status: str = "completed",
    summary: str | None = "A summary.",
    label: str | None = "Research",
    archived_at: datetime | None = None,
) -> FileDTO:
    file_id = uuid4()
    created = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return FileDTO(
        id=file_id,
        project_id=project_id,
        filename=f"{file_id}.md",
        mime_type="text/markdown",
        byte_size=10,
        sha256="a" * 64,
        storage_key="k",
        created_at=created,
        archived_at=archived_at,
        attachments=[
            StoreFileDTO(
                id=uuid4(),
                project_id=project_id,
                store_id=uuid4(),
                file_id=file_id,
                status=status,
                attributes={},
                chunking_strategy={},
                pending_chunk_count=None,
                error=None,
                summary=summary,
                label=label,
                created_at=created,
                completed_at=created if status == "completed" else None,
            )
        ],
    )
