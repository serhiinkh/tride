from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from api.dto import FileDTO, StoreFileDTO
from api.repositories import SuggestedUpdateRepository
from api.services.file_service import FileService
from engine.repositories import ProjectRepository


@dataclass(frozen=True)
class SnapshotFileDTO:
    file_id: UUID
    filename: str
    folder_path: str
    label: str | None
    summary: str | None
    source_type: str
    source_provider: str | None
    sha256: str


@dataclass(frozen=True)
class SnapshotWarningDTO:
    kind: str
    message: str
    target_file_id: UUID | None = None
    suggested_update_id: UUID | None = None


@dataclass(frozen=True)
class ProjectSnapshotDTO:
    markdown: str
    files: list[SnapshotFileDTO]
    warnings: list[SnapshotWarningDTO]
    generated_at: datetime


class ProjectSnapshotService:
    def __init__(self, session: Session) -> None:
        self._files = FileService(session)
        self._projects = ProjectRepository(session)
        self._suggested_updates = SuggestedUpdateRepository(session)

    def build(self, project_id: UUID) -> ProjectSnapshotDTO:
        generated_at = datetime.now(timezone.utc)
        files = [
            _snapshot_file(dto)
            for dto in self._files.list(project_id, active_only=True)
            if dto.archived_at is None
        ]
        files.sort(key=lambda item: (item.folder_path.lower(), item.filename.lower()))
        warnings = _knowledge_review_warnings(self._projects.get(project_id), generated_at)
        warnings.extend(
            [
                SnapshotWarningDTO(
                    kind="open_suggested_update",
                    message=f"Open suggested update: {suggested_update.title}",
                    target_file_id=suggested_update.target_file_id,
                    suggested_update_id=suggested_update.id,
                )
                for suggested_update in self._suggested_updates.list_by_project(
                    project_id,
                    status="open",
                )
            ]
        )
        return ProjectSnapshotDTO(
            markdown=_render_markdown(files, warnings, generated_at),
            files=files,
            warnings=warnings,
            generated_at=generated_at,
        )


def _snapshot_file(dto: FileDTO) -> SnapshotFileDTO:
    attachment = _best_attachment(dto.attachments)
    return SnapshotFileDTO(
        file_id=dto.id,
        filename=dto.filename,
        folder_path=dto.folder_display_path or dto.folder_path or "/",
        label=attachment.label if attachment else None,
        summary=attachment.summary if attachment else None,
        source_type=dto.source_type,
        source_provider=dto.source_provider,
        sha256=dto.sha256,
    )


def _best_attachment(attachments: list[StoreFileDTO]) -> StoreFileDTO | None:
    with_summary = [item for item in attachments if item.summary or item.label]
    if with_summary:
        return max(with_summary, key=lambda item: item.created_at)
    if attachments:
        return max(attachments, key=lambda item: item.created_at)
    return None


def _knowledge_review_warnings(
    project: object | None,
    generated_at: datetime,
) -> list[SnapshotWarningDTO]:
    if project is None:
        return []
    interval_days = getattr(project, "knowledge_review_interval_days", 3)
    if interval_days <= 0:
        return []
    last_run_at = getattr(project, "knowledge_review_last_run_at", None)
    if last_run_at is None:
        return [
            SnapshotWarningDTO(
                kind="knowledge_review_due",
                message=(
                    "Knowledge review has never been run for this project. "
                    "Run run_knowledge_review when project docs may be stale."
                ),
            )
        ]
    if last_run_at.tzinfo is None:
        last_run_at = last_run_at.replace(tzinfo=timezone.utc)
    elapsed_days = (generated_at - last_run_at).days
    if elapsed_days < interval_days:
        return []
    return [
        SnapshotWarningDTO(
            kind="knowledge_review_due",
            message=(
                f"Knowledge review last ran {elapsed_days} days ago, "
                f"exceeding the {interval_days}-day interval."
            ),
        )
    ]


def _render_markdown(
    files: list[SnapshotFileDTO],
    warnings: list[SnapshotWarningDTO],
    generated_at: datetime,
) -> str:
    lines = [
        "# Project Snapshot",
        "",
        f"Generated: {generated_at.isoformat()}",
        "",
    ]
    if warnings:
        lines.append("## Warnings")
        for warning in warnings:
            target = f" file={warning.target_file_id}" if warning.target_file_id is not None else ""
            lines.append(f"- {warning.message}{target}")
        lines.append("")

    lines.append("## Active Files")
    if not files:
        lines.append("- No active files found.")
        return "\n".join(lines)

    for file in files:
        path = _display_file_path(file)
        label = f"; label={file.label}" if file.label else ""
        provider = f"; provider={file.source_provider}" if file.source_provider else ""
        lines.append(
            f"- [file:{file.file_id}] `{path}` "
            f"(source={file.source_type}{provider}; sha256={file.sha256}{label})"
        )
        if file.summary:
            lines.append(f"  Summary: {_compact(file.summary)}")
    return "\n".join(lines)


def _display_file_path(file: SnapshotFileDTO) -> str:
    folder = file.folder_path or "/"
    if folder == "/":
        return file.filename
    return f"{folder.rstrip('/')}/{file.filename}"


def _compact(value: str, limit: int = 500) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1]}..."
