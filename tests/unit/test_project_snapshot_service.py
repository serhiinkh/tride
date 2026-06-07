from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from api.dto import FileDTO, StoreFileDTO
from api.services.project_snapshot_service import ProjectSnapshotService


def test_snapshot_lists_active_files_with_citations_and_summaries() -> None:
    project_id = uuid4()
    active_file_id = uuid4()
    archived_file_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService(
        [
            _file(
                project_id,
                active_file_id,
                filename="plan.md",
                folder_display_path="/Docs",
                sha="a" * 64,
                label="planning",
                summary="Current project plan.  With extra whitespace.",
            ),
            _file(
                project_id,
                archived_file_id,
                filename="old.md",
                folder_display_path="/Archive",
                sha="b" * 64,
                archived_at=datetime(2026, 5, 17, tzinfo=timezone.utc),
            ),
        ]
    )
    service._projects = FakeProjectRepository(_project())
    service._suggested_updates = FakeSuggestedUpdateRepository([])

    snapshot = service.build(project_id)

    assert service._files.list_args == (project_id, True)
    assert [file.file_id for file in snapshot.files] == [active_file_id]
    assert snapshot.files[0].folder_path == "/Docs"
    assert snapshot.files[0].label == "planning"
    assert snapshot.files[0].summary == "Current project plan.  With extra whitespace."
    assert f"[file:{active_file_id}]" in snapshot.markdown
    assert f"[file:{archived_file_id}]" not in snapshot.markdown
    assert "`/Docs/plan.md`" in snapshot.markdown
    assert "Summary: Current project plan. With extra whitespace." in snapshot.markdown


def test_snapshot_includes_open_suggested_updates_as_warnings() -> None:
    project_id = uuid4()
    file_id = uuid4()
    suggested_update_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService(
        [
            _file(
                project_id,
                file_id,
                filename="goals.md",
                folder_display_path="/",
                sha="a" * 64,
            )
        ]
    )
    service._projects = FakeProjectRepository(_project())
    service._suggested_updates = FakeSuggestedUpdateRepository(
        [
            SimpleNamespace(
                id=suggested_update_id,
                target_file_id=file_id,
                title="Resolve conflicting milestone dates",
            )
        ]
    )

    snapshot = service.build(project_id)

    assert service._suggested_updates.list_args == (project_id, "open")
    assert snapshot.warnings[0].suggested_update_id == suggested_update_id
    assert snapshot.warnings[0].target_file_id == file_id
    assert "Open suggested update: Resolve conflicting milestone dates" in snapshot.markdown


def test_snapshot_reports_empty_active_project() -> None:
    project_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService([])
    service._projects = FakeProjectRepository(_project())
    service._suggested_updates = FakeSuggestedUpdateRepository([])

    snapshot = service.build(project_id)

    assert snapshot.files == []
    assert "- No active files found." in snapshot.markdown


def test_snapshot_warns_when_knowledge_review_never_ran() -> None:
    project_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService([])
    service._projects = FakeProjectRepository(
        _project(interval_days=3, last_run_at=None),
    )
    service._suggested_updates = FakeSuggestedUpdateRepository([])

    snapshot = service.build(project_id)

    assert snapshot.warnings[0].kind == "knowledge_review_due"
    assert "Knowledge review has never been run" in snapshot.markdown


def test_snapshot_warns_when_knowledge_review_is_overdue() -> None:
    project_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService([])
    service._projects = FakeProjectRepository(
        _project(
            interval_days=3,
            last_run_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
    )
    service._suggested_updates = FakeSuggestedUpdateRepository([])

    snapshot = service.build(project_id)

    assert snapshot.warnings[0].kind == "knowledge_review_due"
    assert "exceeding the 3-day interval" in snapshot.markdown


def test_snapshot_skips_knowledge_review_warning_when_recent() -> None:
    project_id = uuid4()
    service = ProjectSnapshotService.__new__(ProjectSnapshotService)
    service._files = FakeFileService([])
    service._projects = FakeProjectRepository(
        _project(
            interval_days=3,
            last_run_at=datetime.now(timezone.utc),
        ),
    )
    service._suggested_updates = FakeSuggestedUpdateRepository([])

    snapshot = service.build(project_id)

    assert not [warning for warning in snapshot.warnings if warning.kind == "knowledge_review_due"]


class FakeFileService:
    def __init__(self, files: list[FileDTO]) -> None:
        self._files = files
        self.list_args: tuple[UUID, bool] | None = None

    def list(self, project_id: UUID, *, active_only: bool = False) -> list[FileDTO]:
        self.list_args = (project_id, active_only)
        return self._files


class FakeSuggestedUpdateRepository:
    def __init__(self, suggested_updates: list[SimpleNamespace]) -> None:
        self._suggested_updates = suggested_updates
        self.list_args: tuple[UUID, str | None] | None = None

    def list_by_project(
        self,
        project_id: UUID,
        *,
        status: str | None = None,
    ) -> list[SimpleNamespace]:
        self.list_args = (project_id, status)
        return self._suggested_updates


class FakeProjectRepository:
    def __init__(self, project: SimpleNamespace) -> None:
        self._project = project

    def get(self, project_id: UUID) -> SimpleNamespace:
        return self._project


def _project(
    *,
    interval_days: int = 0,
    last_run_at: datetime | None = datetime(2026, 5, 16, tzinfo=timezone.utc),
) -> SimpleNamespace:
    return SimpleNamespace(
        knowledge_review_interval_days=interval_days,
        knowledge_review_last_run_at=last_run_at,
    )


def _file(
    project_id: UUID,
    file_id: UUID,
    *,
    filename: str,
    folder_display_path: str,
    sha: str,
    label: str | None = None,
    summary: str | None = None,
    archived_at: datetime | None = None,
) -> FileDTO:
    now = datetime(2026, 5, 16, tzinfo=timezone.utc)
    return FileDTO(
        id=file_id,
        project_id=project_id,
        folder_display_path=folder_display_path,
        filename=filename,
        mime_type="text/markdown",
        byte_size=10,
        sha256=sha,
        storage_key=f"{project_id}/{file_id}",
        source_type="direct_upload",
        created_at=now,
        archived_at=archived_at,
        attachments=[
            StoreFileDTO(
                id=uuid4(),
                project_id=project_id,
                store_id=uuid4(),
                file_id=file_id,
                status="completed",
                attributes={},
                chunking_strategy={},
                pending_chunk_count=None,
                error=None,
                summary=summary,
                label=label,
                created_at=now,
                completed_at=now,
            )
        ],
    )
