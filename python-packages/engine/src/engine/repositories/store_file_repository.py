from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from engine.models import DocumentMetadata, StoreFile


class StoreFileRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def find_by_id_in_project(self, project_id: UUID, store_file_id: UUID) -> StoreFile | None:
        return self._s.execute(
            select(StoreFile).where(
                StoreFile.id == store_file_id,
                StoreFile.project_id == project_id,
            )
        ).scalar_one_or_none()

    def get_by_id(self, store_file_id: UUID) -> StoreFile | None:
        return self._s.get(StoreFile, store_file_id)

    def lock_by_id(self, store_file_id: UUID) -> StoreFile | None:
        """SELECT ... FOR UPDATE — used by ingestion to serialize processing."""
        return self._s.execute(
            select(StoreFile).where(StoreFile.id == store_file_id).with_for_update()
        ).scalar_one_or_none()

    def list_by_store(
        self,
        project_id: UUID,
        store_id: UUID,
        status: str | None = None,
    ) -> list[StoreFile]:
        stmt = (
            select(StoreFile)
            .where(
                StoreFile.project_id == project_id,
                StoreFile.store_id == store_id,
            )
            .order_by(StoreFile.created_at.desc())
        )
        if status is not None:
            stmt = stmt.where(StoreFile.status == status)
        return list(self._s.execute(stmt).scalars())

    def list_by_file(self, project_id: UUID, file_id: UUID) -> list[StoreFile]:
        return list(
            self._s.execute(
                select(StoreFile).where(
                    StoreFile.project_id == project_id,
                    StoreFile.file_id == file_id,
                )
            ).scalars()
        )

    def list_by_files(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, list[StoreFile]]:
        found: dict[UUID, list[StoreFile]] = {file_id: [] for file_id in file_ids}
        if file_ids:
            for row in self._s.scalars(
                select(StoreFile).where(
                    StoreFile.project_id == project_id, StoreFile.file_id.in_(file_ids)
                )
            ):
                found[row.file_id].append(row)
        return found

    def lock_by_file(self, project_id: UUID, file_id: UUID) -> list[StoreFile]:
        return list(
            self._s.scalars(
                select(StoreFile)
                .where(StoreFile.project_id == project_id, StoreFile.file_id == file_id)
                .order_by(StoreFile.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    def prepare_retry(self, store_file: StoreFile) -> None:
        store_file.status = "in_progress"
        store_file.error = None
        store_file.completed_at = None

    def list_attached_store_ids_for_file(self, project_id: UUID, file_id: UUID) -> list[UUID]:
        return list(
            self._s.execute(
                select(StoreFile.store_id).where(
                    StoreFile.project_id == project_id,
                    StoreFile.file_id == file_id,
                )
            ).scalars()
        )

    def add(self, store_file: StoreFile) -> None:
        self._s.add(store_file)

    def delete(self, store_file: StoreFile) -> None:
        self._s.delete(store_file)

    def delete_all_for_file(self, project_id: UUID, file_id: UUID) -> None:
        self._s.execute(
            delete(StoreFile).where(
                StoreFile.project_id == project_id,
                StoreFile.file_id == file_id,
            )
        )

    def set_attributes(self, store_file_id: UUID, attributes: dict) -> None:
        self._s.execute(
            update(StoreFile).where(StoreFile.id == store_file_id).values(attributes=attributes)
        )

    def set_pending_chunk_count(self, store_file_id: UUID, count: int) -> None:
        self._s.execute(
            update(StoreFile).where(StoreFile.id == store_file_id).values(pending_chunk_count=count)
        )

    def decrement_pending(self, store_file_id: UUID, by: int) -> int:
        """Atomic decrement; returns new value."""
        return self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(pending_chunk_count=StoreFile.pending_chunk_count - by)
            .returning(StoreFile.pending_chunk_count)
        ).scalar_one()

    def mark_completed(self, store_file_id: UUID, completed_at: datetime) -> None:
        """Sets status=completed unless already failed (don't reverse a failure)."""
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id, StoreFile.status != "failed")
            .values(status="completed", completed_at=completed_at)
        )

    def mark_failed(self, store_file_id: UUID, error: str) -> None:
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(status="failed", error=error)
        )

    def fail_if_in_progress(self, store_file_id: UUID, error: str) -> None:
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id, StoreFile.status == "in_progress")
            .values(status="failed", error=error)
        )

    def set_summary_label(self, store_file_id: UUID, summary: str, label: str) -> None:
        """Persist the auto-generated summary + label, clearing any prior
        `summary_error` so the row reflects the latest successful
        attempt. Run by the `summarize_job` worker handler and the
        one-time backfill CLI."""
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(summary=summary, label=label, summary_error=None)
        )

    def set_summary_error(self, store_file_id: UUID, error: str) -> None:
        """Record that a summarization attempt failed. The file's status
        stays `completed` because chunks + embeddings are fine — only
        the metadata is missing. Truncated to keep the column bounded."""
        self._s.execute(
            update(StoreFile)
            .where(StoreFile.id == store_file_id)
            .values(summary_error=error[:1000])
        )

    def list_completed_without_summary(self, project_id: UUID | None = None) -> list[StoreFile]:
        """Backfill target: files missing either a summary or a document
        metadata card. Includes both never-attempted and
        attempted-then-failed summarization rows (so a single backfill
        run sweeps both), plus older summarized rows that predate
        document metadata extraction.
        `project_id=None` scans every project."""
        stmt = (
            select(StoreFile)
            .outerjoin(DocumentMetadata, DocumentMetadata.file_id == StoreFile.file_id)
            .where(
                StoreFile.status == "completed",
                (StoreFile.summary.is_(None) | DocumentMetadata.file_id.is_(None)),
            )
        )
        if project_id is not None:
            stmt = stmt.where(StoreFile.project_id == project_id)
        return list(self._s.execute(stmt).scalars())

    def list_summary_failed(self, project_id: UUID | None = None) -> list[StoreFile]:
        """Backfill target for the `--retry-failed` mode: only files
        where summarization was attempted and failed (summary_error is
        set). Lets operators sweep failures specifically without
        retrying the never-attempted set."""
        stmt = select(StoreFile).where(
            StoreFile.status == "completed",
            StoreFile.summary.is_(None),
            StoreFile.summary_error.is_not(None),
        )
        if project_id is not None:
            stmt = stmt.where(StoreFile.project_id == project_id)
        return list(self._s.execute(stmt).scalars())

    def list_completed(self, project_id: UUID | None = None) -> list[StoreFile]:
        """All completed files, with or without an existing summary. Used
        by the backfill CLI's `--force` mode to refresh summaries after
        the prompt changes."""
        stmt = select(StoreFile).where(StoreFile.status == "completed")
        if project_id is not None:
            stmt = stmt.where(StoreFile.project_id == project_id)
        return list(self._s.execute(stmt).scalars())
