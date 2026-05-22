from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from api.services.proposed_update_service import (
    ProposedUpdateInvalidError,
    ProposedUpdateNotFoundError,
    ProposedUpdateService,
)


def test_create_proposal_persists_open_record_for_target_file() -> None:
    project_id = uuid4()
    file_id = uuid4()
    client_id = "codex"
    user_id = uuid4()
    session = FakeSession()
    proposals = FakeProposalRepository()
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids={file_id}),
        proposals=proposals,
    )

    dto = service.create(
        project_id=project_id,
        target_file_id=file_id,
        title="Conflict",
        problem="Two sources disagree.",
        proposed_content="Use the newer date.",
        rationale="The newer source is canonical.",
        citations=[{"file_id": str(file_id)}],
        source_client_id=client_id,
        source_user_id=user_id,
    )

    assert dto.status == "open"
    assert dto.target_file_id == file_id
    assert dto.source_client_id == client_id
    assert dto.source_user_id == user_id
    assert proposals.added is not None
    assert proposals.added.project_id == project_id
    assert proposals.added.citations == [{"file_id": str(file_id)}]
    assert session.commits == 1


def test_create_proposal_requires_existing_target_file() -> None:
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids=set()),
        proposals=FakeProposalRepository(),
    )

    with pytest.raises(ProposedUpdateNotFoundError):
        service.create(
            project_id=uuid4(),
            target_file_id=uuid4(),
            title="Conflict",
            problem="Missing file.",
            proposed_content="Update.",
        )


def test_create_proposal_requires_content_or_patch() -> None:
    file_id = uuid4()
    service = _service(
        session=FakeSession(),
        files=FakeFileRepository(existing_file_ids={file_id}),
        proposals=FakeProposalRepository(),
    )

    with pytest.raises(ProposedUpdateInvalidError):
        service.create(
            project_id=uuid4(),
            target_file_id=file_id,
            title="Conflict",
            problem="No resolution supplied.",
        )


def test_set_status_updates_project_scoped_proposal() -> None:
    project_id = uuid4()
    proposal_id = uuid4()
    proposal = _proposal(project_id=project_id, proposal_id=proposal_id)
    session = FakeSession()
    proposals = FakeProposalRepository(existing=[proposal])
    service = _service(
        session=session,
        files=FakeFileRepository(existing_file_ids=set()),
        proposals=proposals,
    )

    dto = service.set_status(
        project_id=project_id,
        proposal_id=proposal_id,
        status="resolved",
    )

    assert dto.status == "resolved"
    assert proposal.status_changed_at is not None
    assert proposals.status_updates == ["resolved"]
    assert session.commits == 1


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1

    def refresh(self, proposal) -> None:
        now = datetime(2026, 5, 22, tzinfo=timezone.utc)
        if proposal.id is None:
            proposal.id = uuid4()
        if proposal.created_at is None:
            proposal.created_at = now
        if proposal.updated_at is None:
            proposal.updated_at = now


class FakeFileRepository:
    def __init__(self, *, existing_file_ids: set[UUID]) -> None:
        self._existing_file_ids = existing_file_ids

    def get(self, project_id: UUID, file_id: UUID):
        return object() if file_id in self._existing_file_ids else None


class FakeProposalRepository:
    def __init__(self, *, existing: list[SimpleNamespace] | None = None) -> None:
        self._existing = existing or []
        self.added = None
        self.status_updates: list[str] = []

    def add(self, proposal) -> None:
        self.added = proposal

    def get(self, project_id: UUID, proposal_id: UUID):
        return next(
            (
                item
                for item in self._existing
                if item.project_id == project_id and item.id == proposal_id
            ),
            None,
        )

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

    def set_status(self, proposal, *, status: str, changed_at: datetime) -> None:
        self.status_updates.append(status)
        proposal.status = status
        proposal.updated_at = changed_at
        proposal.status_changed_at = changed_at


def _service(
    *,
    session: FakeSession,
    files: FakeFileRepository,
    proposals: FakeProposalRepository,
) -> ProposedUpdateService:
    service = ProposedUpdateService.__new__(ProposedUpdateService)
    service._session = session
    service._files = files
    service._proposals = proposals
    return service


def _proposal(*, project_id: UUID, proposal_id: UUID) -> SimpleNamespace:
    now = datetime(2026, 5, 22, tzinfo=timezone.utc)
    return SimpleNamespace(
        id=proposal_id,
        project_id=project_id,
        target_file_id=uuid4(),
        status="open",
        title="Conflict",
        problem="Problem",
        proposed_content="Resolution",
        patch=None,
        rationale=None,
        citations=[],
        source_client_id=None,
        source_user_id=None,
        created_at=now,
        updated_at=now,
        status_changed_at=None,
    )
