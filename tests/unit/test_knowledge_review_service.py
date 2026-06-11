from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from api.dto import FileDTO
from api.services.knowledge_review_service import KnowledgeReviewService


def test_knowledge_review_creates_suggested_update_for_stale_google_drive_doc() -> None:
    project_id = uuid4()
    file_id = uuid4()
    project = SimpleNamespace(knowledge_review_last_run_at=None)
    session = FakeSession()
    suggested_updates = FakeSuggestedUpdateService()
    service = _service(
        session=session,
        projects=FakeProjectRepository(project),
        files=FakeFileService(
            files=[
                _file(project_id, file_id, filename="PLAN.md"),
                _file(project_id, uuid4(), filename="notes.pdf", source_type="direct_upload"),
            ],
            text_by_file_id={
                file_id: (
                    "# Plan\n\n"
                    "## Recently Completed\n\n"
                    "- Suggested Updates workflow.\n\n"
                    "## Next Big Task\n\n"
                    "Add the first external source connector, starting with Google Drive.\n\n"
                    "## Why Google Drive\n\n"
                    "Google Drive commonly contains project specs and roadmaps.\n"
                    "A Drive connector should help Tride answer why decisions were made.\n\n"
                    "## Near-term TODO\n\n"
                    "- Add Google Drive as the first read-only source connector.\n"
                    "- Preserve source URL, modified time, owner, MIME type, and sync status.\n"
                )
            },
        ),
        suggested_updates=suggested_updates,
    )

    result = service.run(
        project_id=project_id,
        change_summary="Google Drive connector has been implemented.",
        max_updates=3,
        source_client_id="codex",
        source_user_id=uuid4(),
    )

    assert len(result.suggested_updates) == 1
    assert project.knowledge_review_last_run_at == result.reviewed_at
    assert session.commits == 1
    created = suggested_updates.created[0]
    assert created["project_id"] == project_id
    assert created["target_file_id"] == file_id
    assert created["source_client_id"] == "codex"
    # The service now submits a unified diff in `patch`. Assertions look at
    # the added lines (lines beginning with "+" but not the file header "+++").
    patch = created["patch"]
    added_lines = "\n".join(
        line[1:]
        for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    removed_lines = "\n".join(
        line[1:]
        for line in patch.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )
    assert "Google Drive connector has been implemented." in added_lines
    assert "- Google Drive connector has been implemented." in added_lines
    assert "## Connector Follow-up" in added_lines
    assert "Remaining work should focus on hardening Google Drive connector" in added_lines
    assert "Add the first external source connector, starting with Google Drive." in removed_lines
    # Lines the rewriter is expected to preserve: they should not appear in the
    # removed half of the diff.
    assert "Google Drive commonly contains project specs and roadmaps." not in removed_lines
    assert "Knowledge Review Note" not in added_lines
    assert created["problem"] == "PLAN.md may have stale knowledge."
    assert created["rationale"].startswith(
        "Knowledge review found that Google Drive connector was already implemented."
    )
    assert created["citations"][0]["matched_terms"] == ["connector", "drive", "google"]


def test_knowledge_review_marks_run_when_no_candidates_match() -> None:
    project_id = uuid4()
    project = SimpleNamespace(knowledge_review_last_run_at=None)
    session = FakeSession()
    service = _service(
        session=session,
        projects=FakeProjectRepository(project),
        files=FakeFileService(
            files=[_file(project_id, uuid4(), filename="README.md")],
            text_by_file_id={},
        ),
        suggested_updates=FakeSuggestedUpdateService(),
    )

    result = service.run(
        project_id=project_id,
        change_summary="Google Drive connector has been implemented.",
    )

    assert result.suggested_updates == []
    assert project.knowledge_review_last_run_at == result.reviewed_at
    assert session.commits == 1


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1


class FakeProjectRepository:
    def __init__(self, project: SimpleNamespace) -> None:
        self._project = project
        self.marked_at: datetime | None = None

    def get(self, project_id: UUID) -> SimpleNamespace:
        return self._project

    def mark_knowledge_review_run(self, project: SimpleNamespace, reviewed_at: datetime) -> None:
        self.marked_at = reviewed_at
        project.knowledge_review_last_run_at = reviewed_at


class FakeFileService:
    def __init__(self, *, files: list[FileDTO], text_by_file_id: dict[UUID, str]) -> None:
        self._files = files
        self._text_by_file_id = text_by_file_id

    def list(self, project_id: UUID, *, active_only: bool = False) -> list[FileDTO]:
        return self._files

    def get(self, project_id: UUID, file_id: UUID) -> FileDTO:
        return next(file for file in self._files if file.id == file_id)

    def read_editable_text(self, project_id: UUID, file_id: UUID) -> tuple[str, str]:
        return self._text_by_file_id.get(file_id, "Current reference material.\n"), "a" * 64


class FakeSuggestedUpdateService:
    def __init__(self) -> None:
        self.created: list[dict] = []

    def create(self, **kwargs):
        self.created.append(kwargs)
        return SimpleNamespace(
            id=uuid4(),
            project_id=kwargs["project_id"],
            target_file_id=kwargs["target_file_id"],
            target_file_sha256="a" * 64,
            status="open",
            title=kwargs["title"],
            problem=kwargs["problem"],
            patch=kwargs.get("patch"),
            rationale=kwargs["rationale"],
            citations=kwargs["citations"],
            source_client_id=kwargs["source_client_id"],
            source_user_id=kwargs["source_user_id"],
            created_at=datetime(2026, 6, 6, tzinfo=timezone.utc),
            updated_at=datetime(2026, 6, 6, tzinfo=timezone.utc),
            status_changed_at=None,
        )


def _service(
    *,
    session: FakeSession,
    projects: FakeProjectRepository,
    files: FakeFileService,
    suggested_updates: FakeSuggestedUpdateService,
) -> KnowledgeReviewService:
    service = KnowledgeReviewService.__new__(KnowledgeReviewService)
    service._session = session
    service._projects = projects
    service._files = files
    service._suggested_updates = suggested_updates
    return service


def _file(
    project_id: UUID,
    file_id: UUID,
    *,
    filename: str,
    source_type: str = "direct_upload",
) -> FileDTO:
    return FileDTO(
        id=file_id,
        project_id=project_id,
        filename=filename,
        mime_type="text/markdown",
        byte_size=10,
        sha256="a" * 64,
        storage_key=f"{project_id}/{file_id}",
        source_type=source_type,
        created_at=datetime(2026, 6, 6, tzinfo=timezone.utc),
        archived_at=None,
        attachments=[],
    )
