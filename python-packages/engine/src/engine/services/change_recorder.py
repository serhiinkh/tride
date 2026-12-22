"""Record who changed or decided what, in the same transaction as the change."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from engine.models import ProjectChange, SuggestedUpdate
from engine.repositories import ProjectChangeRepository

_SYNC_NAMES = {"google_drive": "Google Drive"}


@dataclass(frozen=True)
class Actor:
    """Who made a change, and through what.

    `agent` means a client acted with this user's access. It is not evidence
    that the user confirmed the change, so never present it as their approval."""

    via: str
    user_id: UUID | None = None
    client_id: str | None = None
    client_name: str | None = None

    @classmethod
    def web(cls, user_id: UUID) -> Actor:
        return cls(via="web", user_id=user_id)

    @classmethod
    def agent(cls, user_id: UUID, client_id: str) -> Actor:
        return cls(via="agent", user_id=user_id, client_id=client_id)

    @classmethod
    def sync(cls, provider: str) -> Actor:
        return cls(via="sync", client_name=_SYNC_NAMES.get(provider, provider))


# Content that was already there when recording started. Nobody is credited.
UNKNOWN_ACTOR = Actor(via="unknown")


@dataclass(frozen=True)
class FileChange:
    file_id: UUID
    filename: str
    action: str
    before_sha256: str | None = None
    after_sha256: str | None = None
    version_key: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    suggestion: SuggestedUpdate | None = None
    # The actor's own words, exactly as given. Never filled in for them.
    reason: str | None = None


class ChangeRecorder:
    def __init__(self, session: Session) -> None:
        self._changes = ProjectChangeRepository(session)

    def record(self, project_id: UUID, actor: Actor, *changes: FileChange) -> None:
        """Add the changes without committing. Call it as late as possible: it
        locks the project's sequence until the caller commits."""
        if not changes:
            return
        number = self._changes.next_number(project_id)
        actor_name = self._changes.user_name(actor.user_id)
        client_name = actor.client_name or self._changes.client_name(actor.client_id)
        now = datetime.now(timezone.utc)
        self._changes.add_all(
            [
                ProjectChange(
                    id=uuid4(),
                    project_id=project_id,
                    number=number + offset,
                    file_id=change.file_id,
                    filename=change.filename,
                    action=change.action,
                    via=actor.via,
                    actor_user_id=actor.user_id,
                    actor_name=actor_name,
                    client_id=actor.client_id,
                    client_name=client_name,
                    before_sha256=change.before_sha256,
                    after_sha256=change.after_sha256,
                    version_key=change.version_key,
                    details=change.details,
                    reason=(change.reason or "").strip() or None,
                    created_at=now,
                    **self._proposal(change.suggestion),
                )
                for offset, change in enumerate(changes)
            ]
        )

    def _proposal(self, suggestion: SuggestedUpdate | None) -> dict[str, Any]:
        if suggestion is None:
            return {}
        return {
            "suggested_update_id": suggestion.id,
            "proposal_title": suggestion.title,
            "proposal_rationale": suggestion.rationale,
            "proposed_by_user_id": suggestion.source_user_id,
            "proposed_by_name": self._changes.user_name(suggestion.source_user_id),
            "proposed_client_id": suggestion.source_client_id,
            "proposed_client_name": self._changes.client_name(suggestion.source_client_id),
        }
