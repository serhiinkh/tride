from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from api.dto import FileDTO, StoreFileDTO
from api.mcp_server import _format_document_search_summary
from api.services.document_discovery_service import (
    _best_attachment,
    _folder_summaries,
    _normalise_candidate,
    _query_terms,
)


def test_query_terms_remove_generic_words_and_keep_specific_terms() -> None:
    assert _query_terms("What was discussed on the latest FieldSense design meeting?") == [
        "discussed",
        "fieldsense",
        "design",
    ]


def test_best_attachment_prefers_completed_store_file() -> None:
    in_progress = _store_file(status="in_progress", label="Draft")
    completed = _store_file(status="completed", label="Ready")

    assert _best_attachment([in_progress, completed]) == completed


def test_folder_summaries_group_files_by_display_path() -> None:
    project_id = uuid4()
    files = [
        _file(project_id=project_id, folder_display_path="/Meetings", filename="a.pdf"),
        _file(project_id=project_id, folder_display_path="/Meetings", filename="b.pdf"),
        _file(project_id=project_id, folder_display_path="/Specs", filename="c.pdf"),
        _file(project_id=project_id, folder_display_path="/", filename="root.pdf"),
    ]

    assert _folder_summaries(files) == [
        {"folder_path": "/Meetings", "file_count": 2},
        {"folder_path": "/Specs", "file_count": 1},
    ]


def test_document_candidate_normalises_dates_for_mcp_output() -> None:
    candidate = SimpleNamespace(
        file_id=uuid4(),
        filename="FieldSense - Design Meeting.pdf",
        folder_path="/Meetings",
        document_kind="meeting_notes",
        artifact_role="transcript",
        event_at=datetime(2026, 6, 3, 13, 9, tzinfo=timezone.utc),
        effective_at=None,
        event_precision=None,
        effective_precision=None,
        source_modified_at=None,
        metadata_text="custom recommendation workflow",
    )

    result = _normalise_candidate(candidate)

    assert result["filename"] == "FieldSense - Design Meeting.pdf"
    assert result["event_at"] == "2026-06-03T13:09:00+00:00"
    assert result["metadata_text"] == "custom recommendation workflow"


def test_document_search_summary_guides_progressive_disclosure() -> None:
    file_id = str(uuid4())
    result = {
        "query": "custom recommendations",
        "documents": [
            {
                "file_id": file_id,
                "filename": "FieldSense - Design Meeting.pdf",
                "document_kind": "meeting_notes",
                "event_at": "2026-06-03T13:09:00+00:00",
            }
        ],
    }

    summary = _format_document_search_summary(result)

    assert f"file={file_id}" in summary
    assert "Use read_document_card(file_id=...)" in summary


def _file(
    *,
    project_id,
    folder_display_path: str,
    filename: str,
) -> FileDTO:
    return FileDTO(
        id=uuid4(),
        project_id=project_id,
        folder_path=folder_display_path,
        folder_display_path=folder_display_path,
        filename=filename,
        mime_type="application/pdf",
        byte_size=100,
        sha256="a" * 64,
        storage_key="storage-key",
        source_type="direct_upload",
        created_at=datetime.now(timezone.utc),
        attachments=[],
    )


def _store_file(*, status: str, label: str) -> StoreFileDTO:
    now = datetime.now(timezone.utc)
    return StoreFileDTO(
        id=uuid4(),
        project_id=uuid4(),
        store_id=uuid4(),
        file_id=uuid4(),
        status=status,
        attributes={},
        chunking_strategy={},
        pending_chunk_count=None,
        error=None,
        summary=None,
        label=label,
        summary_error=None,
        created_at=now,
        completed_at=now if status == "completed" else None,
    )
