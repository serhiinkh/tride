from __future__ import annotations

import difflib
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from api.services.suggested_update_service import (
    SuggestedUpdateInvalidError,
    SuggestedUpdateNotFoundError,
    SuggestedUpdateService,
)
import api.services.suggested_update_service as suggested_update_service
from engine.services import Actor

ACTOR = Actor.web(uuid4())


def _make_patch(old: str, new: str, filename: str = "test.md") -> str:
    """Produce a unified diff suitable for the SuggestedUpdate.patch field."""
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            n=3,
        )
    )


def test_create_suggested_update_persists_open_record_for_target_file(monkeypatch) -> None:
    project_id = uuid4()
    file_id = uuid4()
    client_id = "codex"
    user_id = uuid4()
    session = FakeSession()
    suggested_updates = FakeSuggestedUpdateRepository()
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=suggested_updates,
    )
    monkeypatch.setattr(
        suggested_update_service,
        "FileService",
        lambda session: FakeFileService(text=("Old date\n", "a" * 64)),
    )

    dto = service.create(
        project_id=project_id,
        target_file_id=file_id,
        title="Conflict",
        problem="Two sources disagree.",
        patch=_make_patch("Old date\n", "Use the newer date.\n"),
        rationale="The newer source is canonical.",
        citations=[{"file_id": str(file_id)}],
        source_client_id=client_id,
        source_user_id=user_id,
    )

    assert dto.status == "open"
    assert dto.target_file_id == file_id
    assert dto.target_file_sha256 == "a" * 64
    assert dto.source_client_id == client_id
    assert dto.source_user_id == user_id
    assert suggested_updates.added is not None
    assert suggested_updates.added.project_id == project_id
    assert suggested_updates.added.citations == [{"file_id": str(file_id)}]
    assert session.commits == 1


def test_apply_suggested_update_updates_text_and_resolves(monkeypatch) -> None:
    project_id = uuid4()
    file_id = uuid4()
    suggested_update_id = uuid4()
    suggested_update = _suggested_update(
        project_id=project_id,
        suggested_update_id=suggested_update_id,
        file_id=file_id,
        patch=_make_patch("Original content\n", "Updated content\n"),
    )
    fake_file_service = FakeFileService(text=("Original content\n", "a" * 64))
    monkeypatch.setattr(
        suggested_update_service,
        "FileService",
        lambda session: fake_file_service,
    )
    session = FakeSession()
    suggested_updates = FakeSuggestedUpdateRepository(existing=[suggested_update])
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=suggested_updates,
    )

    dto = service.apply(project_id=project_id, suggested_update_id=suggested_update_id, actor=ACTOR)

    assert dto.status == "resolved"
    assert fake_file_service.update_args == (
        project_id,
        file_id,
        "Updated content\n",
        "a" * 64,
    )
    assert suggested_updates.status_updates == ["resolved"]


def test_apply_suggested_update_rejects_stale_file(monkeypatch) -> None:
    project_id = uuid4()
    file_id = uuid4()
    suggested_update_id = uuid4()
    suggested_update = _suggested_update(
        project_id=project_id,
        suggested_update_id=suggested_update_id,
        file_id=file_id,
        patch=_make_patch("Original content\n", "Updated content\n"),
    )
    monkeypatch.setattr(
        suggested_update_service,
        "FileService",
        lambda session: FakeFileService(text=("Original content\n", "b" * 64)),
    )
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=FakeSuggestedUpdateRepository(existing=[suggested_update]),
    )

    with pytest.raises(suggested_update_service.FileConflictError):
        service.apply(project_id=project_id, suggested_update_id=suggested_update_id, actor=ACTOR)


def test_create_suggested_update_requires_existing_target_file() -> None:
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids=set()),
        suggested_updates=FakeSuggestedUpdateRepository(),
    )

    with pytest.raises(SuggestedUpdateNotFoundError):
        service.create(
            project_id=uuid4(),
            target_file_id=uuid4(),
            title="Conflict",
            problem="Missing file.",
            patch=_make_patch("Old\n", "New\n"),
        )


def test_create_suggested_update_rejects_malformed_patch(monkeypatch) -> None:
    """Patches that don't parse or don't apply against the current file
    should be rejected at create time, not stored as broken records."""
    file_id = uuid4()
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=FakeSuggestedUpdateRepository(),
    )
    monkeypatch.setattr(
        suggested_update_service,
        "FileService",
        lambda session: FakeFileService(text=("Real content\n", "a" * 64)),
    )

    # Missing line numbers in `@@` — same shape as the legacy bug.
    malformed_patch = "--- a/x.md\n+++ b/x.md\n@@\n Real content\n+New line\n"

    with pytest.raises(SuggestedUpdateInvalidError):
        service.create(
            project_id=uuid4(),
            target_file_id=file_id,
            title="Bad",
            problem="Malformed",
            patch=malformed_patch,
        )


def test_create_suggested_update_rejects_stale_patch(monkeypatch) -> None:
    """A patch whose context no longer matches the current file is also
    rejected — accepting it would just create an un-applyable record."""
    file_id = uuid4()
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=FakeSuggestedUpdateRepository(),
    )
    monkeypatch.setattr(
        suggested_update_service,
        "FileService",
        lambda session: FakeFileService(text=("Current content\n", "a" * 64)),
    )

    stale_patch = _make_patch(
        "Something completely different\n",
        "Replacement\n",
    )

    with pytest.raises(SuggestedUpdateInvalidError):
        service.create(
            project_id=uuid4(),
            target_file_id=file_id,
            title="Stale",
            problem="Stale",
            patch=stale_patch,
        )


def test_create_suggested_update_accepts_patch_against_non_editable_file(monkeypatch) -> None:
    """Files we can't read as editable text (e.g. binary, connector-synced)
    skip patch validation and pass through; the reviewer can still see the
    patch as a prose proposal."""
    file_id = uuid4()
    suggested_updates = FakeSuggestedUpdateRepository()
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=suggested_updates,
    )

    def _raise_unsupported(session):
        class _Raiser:
            def read_editable_text(self, *args, **kwargs):
                raise suggested_update_service.EditableTextUnsupportedError("binary")

        return _Raiser()

    monkeypatch.setattr(suggested_update_service, "FileService", _raise_unsupported)

    dto = service.create(
        project_id=uuid4(),
        target_file_id=file_id,
        title="Note",
        problem="Heads up about a binary file",
        patch="--- a/x\n+++ b/x\n@@ -1 +1 @@\n-anything\n+anything else\n",
    )
    assert dto.status == "open"


def test_create_suggested_update_requires_patch() -> None:
    file_id = uuid4()
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        suggested_updates=FakeSuggestedUpdateRepository(),
    )

    with pytest.raises(SuggestedUpdateInvalidError):
        service.create(
            project_id=uuid4(),
            target_file_id=file_id,
            title="Conflict",
            problem="No patch supplied.",
            patch="",
        )


def test_set_status_updates_project_scoped_suggested_update() -> None:
    project_id = uuid4()
    suggested_update_id = uuid4()
    suggested_update = _suggested_update(
        project_id=project_id, suggested_update_id=suggested_update_id
    )
    session = FakeSession()
    suggested_updates = FakeSuggestedUpdateRepository(existing=[suggested_update])
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids={suggested_update.target_file_id}),
        suggested_updates=suggested_updates,
    )

    dto = service.set_status(
        project_id=project_id,
        suggested_update_id=suggested_update_id,
        status="resolved",
        actor=ACTOR,
    )

    assert dto.status == "resolved"
    assert suggested_update.status_changed_at is not None
    assert suggested_updates.status_updates == ["resolved"]
    assert session.commits == 1


def test_set_status_can_dismiss_suggested_update() -> None:
    project_id = uuid4()
    suggested_update_id = uuid4()
    suggested_update = _suggested_update(
        project_id=project_id, suggested_update_id=suggested_update_id
    )
    session = FakeSession()
    suggested_updates = FakeSuggestedUpdateRepository(existing=[suggested_update])
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids={suggested_update.target_file_id}),
        suggested_updates=suggested_updates,
    )

    dto = service.set_status(
        project_id=project_id,
        suggested_update_id=suggested_update_id,
        status="dismissed",
        actor=ACTOR,
    )

    assert dto.status == "dismissed"
    assert suggested_update.status_changed_at is not None
    assert suggested_updates.status_updates == ["dismissed"]
    ((_, actor, (change,)),) = service._changes.recorded
    assert (actor, change.action, change.suggestion) == (
        ACTOR,
        "suggestion_dismissed",
        suggested_update,
    )
    assert session.commits == 1


class FakeRecorder:
    def __init__(self) -> None:
        self.recorded: list = []

    def record(self, project_id, actor, *changes) -> None:
        self.recorded.append((project_id, actor, changes))


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1

    def refresh(self, suggested_update) -> None:
        now = datetime(2026, 5, 22, tzinfo=timezone.utc)
        if suggested_update.id is None:
            suggested_update.id = uuid4()
        if suggested_update.created_at is None:
            suggested_update.created_at = now
        if suggested_update.updated_at is None:
            suggested_update.updated_at = now


class FakeFileRepository:
    def __init__(self, *, existing_file_ids: set[UUID]) -> None:
        self._existing_file_ids = existing_file_ids

    def get(self, project_id: UUID, file_id: UUID):
        if file_id not in self._existing_file_ids:
            return None
        return SimpleNamespace(id=file_id, filename="test.md", sha256="a" * 64)


class FakeFileService:
    def __init__(self, *, text: tuple[str, str]) -> None:
        self.text = text
        self.update_args: tuple[UUID, UUID, str, str] | None = None

    def read_editable_text(self, project_id: UUID, file_id: UUID) -> tuple[str, str]:
        return self.text

    def stage_editable_text(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        content: str,
        expected_sha256: str,
        actor: Actor,
        suggestion,
        reason: str | None = None,
    ):
        self.update_args = (project_id, file_id, content, expected_sha256)
        self.recorded = (actor, suggestion)
        return "staged"

    def finish_editable_text(self, staged) -> None:
        assert staged == "staged"


class FakeSuggestedUpdateRepository:
    def __init__(self, *, existing: list[SimpleNamespace] | None = None) -> None:
        self._existing = existing or []
        self.added = None
        self.status_updates: list[str] = []

    def add(self, suggested_update) -> None:
        self.added = suggested_update

    def get(self, project_id: UUID, suggested_update_id: UUID):
        return next(
            (
                item
                for item in self._existing
                if item.project_id == project_id and item.id == suggested_update_id
            ),
            None,
        )

    lock = get

    def list_by_project(
        self,
        project_id: UUID,
        *,
        status: str | None = None,
    ) -> list[SimpleNamespace]:
        return [
            item
            for item in self._existing
            if item.project_id == project_id and (status is None or item.status == status)
        ]

    def set_status(self, suggested_update, *, status: str, changed_at: datetime) -> None:
        self.status_updates.append(status)
        suggested_update.status = status
        suggested_update.updated_at = changed_at
        suggested_update.status_changed_at = changed_at


def _service(
    *,
    session: FakeSession,
    files: FakeFileRepository,
    suggested_updates: FakeSuggestedUpdateRepository,
) -> SuggestedUpdateService:
    service = SuggestedUpdateService.__new__(SuggestedUpdateService)
    service._session = session
    service._files = files
    service._suggested_updates = suggested_updates
    service._changes = FakeRecorder()
    return service


def _suggested_update(
    *,
    project_id: UUID,
    suggested_update_id: UUID,
    file_id: UUID | None = None,
    patch: str | None = None,
) -> SimpleNamespace:
    now = datetime(2026, 5, 22, tzinfo=timezone.utc)
    return SimpleNamespace(
        id=suggested_update_id,
        project_id=project_id,
        target_file_id=file_id or uuid4(),
        target_file_sha256="a" * 64,
        status="open",
        title="Conflict",
        problem="Problem",
        patch=patch,
        rationale=None,
        citations=[],
        source_client_id=None,
        source_user_id=None,
        created_at=now,
        updated_at=now,
        status_changed_at=None,
    )
