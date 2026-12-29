from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from engine.models import OAuthClient, Project, ProjectChange, User
from engine.readers import all_files


class ProjectChangeRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def next_number(self, project_id: UUID) -> int:
        """Lock the project until commit and return its next change number.

        The lock makes numbers visible in order, so a reader that has seen
        number N never misses a lower one. `FOR NO KEY UPDATE` does not block
        inserts that reference the project."""
        self.lock_project(project_id)
        with all_files(self._s):
            return self.latest_number(project_id) + 1

    def lock_project(self, project_id: UUID) -> None:
        self._s.execute(
            select(Project.id).where(Project.id == project_id).with_for_update(key_share=True)
        )

    def count_agent_created_files(
        self, project_id: UUID, user_id: UUID | None, *, since: datetime
    ) -> int:
        """Files that agents created with this person's access, also ones deleted since."""
        return self._s.execute(
            select(func.count())
            .select_from(ProjectChange)
            .where(
                ProjectChange.project_id == project_id,
                ProjectChange.actor_user_id == user_id,
                ProjectChange.via == "agent",
                ProjectChange.action == "created",
                ProjectChange.created_at >= since,
            )
        ).scalar_one()

    def add_all(self, changes: list[ProjectChange]) -> None:
        self._s.add_all(changes)
        self._s.flush()

    def list_by_project(self, project_id: UUID) -> list[ProjectChange]:
        return list(
            self._s.execute(
                select(ProjectChange)
                .where(ProjectChange.project_id == project_id)
                .order_by(ProjectChange.number)
            ).scalars()
        )

    def list_recent(
        self,
        project_id: UUID,
        *,
        limit: int,
        file_id: UUID | None = None,
        before_number: int | None = None,
        decisions_only: bool = False,
    ) -> list[ProjectChange]:
        """Newest first."""
        query = select(ProjectChange).where(ProjectChange.project_id == project_id)
        if file_id is not None:
            query = query.where(ProjectChange.file_id == file_id)
        if before_number is not None:
            query = query.where(ProjectChange.number < before_number)
        if decisions_only:
            query = query.where(ProjectChange.suggested_update_id.is_not(None))
        return list(
            self._s.execute(query.order_by(ProjectChange.number.desc()).limit(limit)).scalars()
        )

    def latest_number(self, project_id: UUID) -> int:
        return (
            self._s.execute(
                select(func.max(ProjectChange.number)).where(ProjectChange.project_id == project_id)
            ).scalar_one()
            or 0
        )

    def list_between(
        self,
        project_id: UUID,
        *,
        after_number: int,
        up_to_number: int,
        limit: int,
        file_id: UUID | None = None,
    ) -> list[ProjectChange]:
        """Oldest first."""
        query = select(ProjectChange).where(
            ProjectChange.project_id == project_id,
            ProjectChange.number > after_number,
            ProjectChange.number <= up_to_number,
        )
        if file_id is not None:
            query = query.where(ProjectChange.file_id == file_id)
        return list(self._s.execute(query.order_by(ProjectChange.number).limit(limit)).scalars())

    def dismissal_reasons(self, project_id: UUID, suggestion_ids: list[UUID]) -> dict[UUID, str]:
        """The reason of each suggestion's latest dismissal, where one was given."""
        if not suggestion_ids:
            return {}
        rows = self._s.execute(
            select(ProjectChange.suggested_update_id, ProjectChange.reason)
            .where(
                ProjectChange.project_id == project_id,
                ProjectChange.action == "suggestion_dismissed",
                ProjectChange.suggested_update_id.in_(suggestion_ids),
            )
            .order_by(ProjectChange.number)
        )
        latest = {suggestion_id: reason for suggestion_id, reason in rows}
        return {key: reason for key, reason in latest.items() if reason}

    def get(self, project_id: UUID, number: int) -> ProjectChange | None:
        return self._s.execute(
            select(ProjectChange).where(
                ProjectChange.project_id == project_id, ProjectChange.number == number
            )
        ).scalar_one_or_none()

    def previous_version(self, change: ProjectChange) -> ProjectChange | None:
        """The saved content this change started from, if history has it."""
        if change.before_sha256 is None:
            return None
        return self._s.execute(
            select(ProjectChange)
            .where(
                ProjectChange.project_id == change.project_id,
                ProjectChange.file_id == change.file_id,
                ProjectChange.number < change.number,
                ProjectChange.after_sha256 == change.before_sha256,
                ProjectChange.version_key.is_not(None),
            )
            .order_by(ProjectChange.number.desc())
            .limit(1)
        ).scalar_one_or_none()

    def last_content_changes(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, datetime]:
        """When the content of each file last changed. The upload itself is not a change."""
        if not file_ids:
            return {}
        rows = self._s.execute(
            select(ProjectChange.file_id, func.max(ProjectChange.created_at))
            .where(
                ProjectChange.project_id == project_id,
                ProjectChange.file_id.in_(file_ids),
                ProjectChange.before_sha256.is_not(None),
                ProjectChange.after_sha256.is_not(None),
                ProjectChange.before_sha256 != ProjectChange.after_sha256,
            )
            .group_by(ProjectChange.file_id)
        )
        return {file_id: changed_at for file_id, changed_at in rows}

    def latest_version(self, project_id: UUID, file_id: UUID) -> ProjectChange | None:
        """The newest change of this file that has saved content."""
        return self._s.execute(
            select(ProjectChange)
            .where(
                ProjectChange.project_id == project_id,
                ProjectChange.file_id == file_id,
                ProjectChange.version_key.is_not(None),
            )
            .order_by(ProjectChange.number.desc())
            .limit(1)
        ).scalar_one_or_none()

    def version_with_hash(
        self, project_id: UUID, file_id: UUID, sha256: str
    ) -> ProjectChange | None:
        """The newest saved version of a file that has exactly this content."""
        return self._s.execute(
            select(ProjectChange)
            .where(
                ProjectChange.project_id == project_id,
                ProjectChange.file_id == file_id,
                ProjectChange.after_sha256 == sha256,
                ProjectChange.version_key.is_not(None),
            )
            .order_by(ProjectChange.number.desc())
            .limit(1)
        ).scalar_one_or_none()

    def version_keys_of(self, project_id: UUID, file_ids: list[UUID]) -> list[str]:
        return [
            key
            for key in self._s.scalars(
                select(ProjectChange.version_key).where(
                    ProjectChange.project_id == project_id, ProjectChange.file_id.in_(file_ids)
                )
            )
            if key
        ]

    def version_keys(self, project_id: UUID, file_id: UUID) -> list[str]:
        return list(
            self._s.execute(
                select(ProjectChange.version_key).where(
                    ProjectChange.project_id == project_id,
                    ProjectChange.file_id == file_id,
                    ProjectChange.version_key.is_not(None),
                )
            ).scalars()
        )

    def clear_version_keys(self, project_id: UUID, file_id: UUID) -> None:
        self._s.execute(
            update(ProjectChange)
            .where(ProjectChange.project_id == project_id, ProjectChange.file_id == file_id)
            .values(version_key=None)
        )

    def forget_files(self, project_id: UUID, file_ids: list[UUID]) -> None:
        """Remove the records of files, including their names. The newest number of the project
        stays taken, because agents ask for changes after the last number they saw."""
        with all_files(self._s):
            newest = self.next_number(project_id) - 1
        ours = (ProjectChange.project_id == project_id, ProjectChange.file_id.in_(file_ids))
        self._s.execute(delete(ProjectChange).where(*ours, ProjectChange.number < newest))
        self._s.execute(
            update(ProjectChange)
            .where(*ours)
            .values(
                filename="",
                via="sync",
                reason=None,
                proposal_title=None,
                proposal_rationale=None,
                details={},
                version_key=None,
            )
        )

    def user_name(self, user_id: UUID | None) -> str | None:
        user = self._s.get(User, user_id) if user_id is not None else None
        return (user.name or "").strip() or None if user is not None else None

    def client_name(self, client_id: str | None) -> str | None:
        client = self._s.get(OAuthClient, client_id) if client_id is not None else None
        if client is None:
            return None
        name = str((client.client_metadata or {}).get("client_name") or "").strip()
        return name[:255] or None
