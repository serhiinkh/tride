from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from api.services import document_scope_service
from api.services.document_scope_service import build_document_scope
from engine.services.summarization_service import _infer_datetime_from_text, _parse_response


def test_parse_response_accepts_generic_document_metadata() -> None:
    parsed = _parse_response(
        """
        {
          "summary": "Standup reviewed deployment status and remaining blockers.",
          "label": "Meeting Notes",
          "document_kind": "meeting_notes",
          "artifact_role": "transcript",
          "event_at": "2026-06-03T12:12:00-03:00",
          "effective_at": null,
          "entities": ["FieldSense", "Rahul Sahu"],
          "topics": ["deployment", "charts"],
          "status_signals": ["blocked"],
          "confidence": 0.9
        }
        """
    )

    assert parsed.document_kind == "meeting_notes"
    assert parsed.artifact_role == "transcript"
    assert parsed.event_at is not None
    assert parsed.event_at.isoformat() == "2026-06-03T12:12:00-03:00"
    assert parsed.entities == ["FieldSense", "Rahul Sahu"]
    assert parsed.topics == ["deployment", "charts"]
    assert parsed.status_signals == ["blocked"]
    assert parsed.confidence == 0.9


def test_parse_response_keeps_summary_label_backward_compatibility() -> None:
    parsed = _parse_response('{"summary": "Project overview.", "label": "Project Docs"}')

    assert parsed.summary == "Project overview."
    assert parsed.label == "Project Docs"
    assert parsed.document_kind is None
    assert parsed.event_at is None


def test_infer_datetime_from_filename_with_gmt_offset() -> None:
    parsed = _infer_datetime_from_text(
        "FieldSense - Standup meeting - 2026_06_03 12:12 GMT-03:00 - Notes.docx"
    )

    assert parsed is not None
    assert parsed.isoformat() == "2026-06-03T12:12:00-03:00"


def test_build_document_scope_uses_latest_meeting_metadata(monkeypatch) -> None:
    project_id = uuid4()
    newest = SimpleNamespace(
        file_id=uuid4(),
        filename="Standup June 3",
        folder_path="/Meetings/2026-06",
        document_kind="meeting_notes",
        artifact_role="transcript",
        event_at=datetime(2026, 6, 3, tzinfo=timezone.utc),
        effective_at=None,
        source_modified_at=None,
        metadata_text="standup deployment",
    )
    older = SimpleNamespace(
        file_id=uuid4(),
        filename="Standup June 2",
        folder_path="/Meetings/2026-06",
        document_kind="meeting_notes",
        artifact_role="transcript",
        event_at=datetime(2026, 6, 2, tzinfo=timezone.utc),
        effective_at=None,
        source_modified_at=None,
        metadata_text="standup charts",
    )

    class Repo:
        def __init__(self, session) -> None:
            pass

        def find_candidates(self, **kwargs):
            assert kwargs["project_id"] == project_id
            assert kwargs["document_kinds"] == ["meeting_notes", "transcript"]
            assert kwargs["order_latest"] is True
            return [newest, older]

    monkeypatch.setattr(document_scope_service, "DocumentMetadataRepository", Repo)

    scope = build_document_scope(object(), project_id=project_id, user_query="last meeting")

    assert scope is not None
    assert scope.answer_mode == "scoped_search"
    assert scope.file_ids == [newest.file_id, older.file_id]
    assert scope.evidence_query == "what was discussed"
