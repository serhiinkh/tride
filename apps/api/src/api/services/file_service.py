"""File upload + lifecycle, scoped to a project.

Upload combines two operations: persist the File row AND create a fresh
StoreFile attachment in the project's default store, then enqueue ingestion.
This is the only way files enter a project.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from api.dto import ChunkPreviewDTO, FileDTO, StoreFileDTO
from api.folder_paths import display_path_for_folder_id
from engine.config import get_settings
from engine.document_tags import normalize_tags
from engine.document_dates import describe_dates
from engine.file_notes import ordered_chunk_texts
from engine.models import File, StoreFile, SuggestedUpdate
from engine.names import has_control_chars, single_line
from engine.queues import get_queue
from engine.repositories import (
    CardRepository,
    ChunkRepository,
    DocumentMetadataRepository,
    ConnectedSourceItemRepository,
    FileAccessRepository,
    FileNoteRepository,
    FileRepository,
    FolderRepository,
    ProjectChangeRepository,
    StoreRepository,
    StoreFileRepository,
)
from engine.services import (
    UNKNOWN_ACTOR,
    Actor,
    CardService,
    ChangeRecorder,
    FileChange,
    remove_outdated_notes,
)
from engine.storage import get_file_storage


# Allowlist of file extensions we accept for ingestion. Aligned with what
# Docling can actually parse well in the default DocumentConverter pipeline.
# Audio/video, specialized XML (USPTO/JATS/XBRL), METS_GBS archives, and
# Docling's own JSON round-trip format are deliberately excluded — the
# audio pipeline isn't wired and the rest are too niche to surface.
ALLOWED_EXTENSIONS = frozenset(
    {
        # Office documents
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        # Markup / plain text (Docling treats .txt as Markdown)
        ".md",
        ".txt",
        ".html",
        ".htm",
        ".adoc",
        ".tex",
        # Tabular
        ".csv",
        # Images — go through Docling's OCR pipeline
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
        ".bmp",
        ".webp",
    }
)

EDITABLE_TEXT_MIME_TYPES = {".md": "text/markdown", ".txt": "text/plain"}
EDITABLE_DIRECT_UPLOAD_EXTENSIONS = frozenset(EDITABLE_TEXT_MIME_TYPES)
_FILENAME_MAX = 512
# Enough for a first set of project notes, and stops an agent stuck in a loop.
MAX_AGENT_FILES_PER_HOUR = 30
_FORBIDDEN_FILENAME_CHARS = {"/", "\\"}

# Human-readable summary used in error messages on both sides of the API.
SUPPORTED_TYPES_SUMMARY = (
    "PDF, Word, PowerPoint, Excel, CSV, Markdown, plain text, HTML, "
    "AsciiDoc, LaTeX, and common image formats"
)


class AgentFileLimitError(ValueError):
    """Raised when agents created too many files with one person's access."""


class FileTooLargeError(ValueError):
    """Raised when an uploaded file exceeds `settings.max_file_bytes`."""


class UnsupportedFileTypeError(ValueError):
    """Raised when the file's extension is not on the allowlist. Message
    is user-facing — the API surfaces it verbatim in the 415 response so
    the UI can show the user why their upload was rejected."""

    def __init__(self, extension: str) -> None:
        ext_label = extension or "no extension"
        super().__init__(
            f"File type {ext_label!r} isn't supported. Supported types: {SUPPORTED_TYPES_SUMMARY}."
        )
        self.extension = extension


class FileNotFoundError(LookupError):
    """Raised when the file isn't in the requested project."""


class ChunkNotFoundError(LookupError):
    """Raised when a chunk lookup (e.g. citation context) misses — the chunk
    is gone (file deleted, re-ingested) or never belonged to the project."""


class EditableTextUnsupportedError(ValueError):
    """Raised when a file is not supported by the text editor."""


class EditableTextDecodeError(ValueError):
    """Raised when an editable text file is not valid UTF-8."""


class FileConflictError(RuntimeError):
    """Raised when optimistic locking or project-level SHA uniqueness fails."""


class FileRetryUnavailableError(RuntimeError):
    """Raised when a retry could not be submitted to the processing queue."""


class FileNameInvalidError(ValueError):
    """Raised when a filename is empty, too long, or changes file type."""


class FileNameTakenError(FileConflictError):
    """Raised when a new text file would share its name with one in the same folder."""

    def __init__(self, existing: File) -> None:
        super().__init__(f"{existing.filename} already exists in this folder")
        self.file_id = existing.id


class FileMetadataUnsupportedError(ValueError):
    """Raised when metadata changes are attempted on connector-backed files."""


class FileReplaceUnsupportedError(ValueError):
    """Raised for files that are edited in Tride or come from a connected source."""


class FolderNotFoundError(LookupError):
    """Raised when an upload references a folder that doesn't exist (or
    belongs to a different project)."""


class DefaultStoreMissingError(RuntimeError):
    """Raised if a project has no default store (data inconsistency — should never happen
    because ProjectService.create() always provisions one)."""


@dataclass(frozen=True)
class FileOrigin:
    """What a reader needs to recognize the document behind a passage."""

    filename: str
    folder_path: str
    source_type: str
    source_provider: str | None
    dates: str | None = None


@dataclass(frozen=True)
class StagedText:
    """Text written but not committed. `store_file` is None if nothing changed."""

    file: File
    store_file: StoreFile | None


class FileService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._files = FileRepository(session)
        self._cards = CardRepository(session)
        self._chunks = ChunkRepository(session)
        self._store_files = StoreFileRepository(session)
        self._stores = StoreRepository(session)
        self._folders = FolderRepository(session)
        self._storage = get_file_storage()
        self._queue = get_queue()
        self._changes = ChangeRecorder(session)
        self._changes_repo = ProjectChangeRepository(session)
        self._folder_display_cache: dict[UUID, dict[UUID, str]] = {}
        self._document_metadata = DocumentMetadataRepository(session)
        self._notes = FileNoteRepository(session)
        self._labels: dict[UUID, tuple[str | None, list[str]]] = {}
        self._file_access = FileAccessRepository(session)
        self._public: dict[UUID, bool] = {}

    def retry_processing(self, project_id: UUID, file_id: UUID) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        if row.archived_at is not None:
            raise FileConflictError("Restore this file before retrying processing.")
        attachments = self._store_files.lock_by_file(project_id, file_id)
        failed = [attachment for attachment in attachments if attachment.status == "failed"]
        if not failed:
            raise FileConflictError("Only failed files can be retried.")
        try:
            for attachment in failed:
                self._store_files.prepare_retry(attachment)
                # The worker locks this row too. It cannot run until commit,
                # and ignores messages from a request that was rolled back.
                self._queue.enqueue("retry_ingest_job", {"store_file_id": str(attachment.id)})
        except Exception as exc:
            self._session.rollback()
            raise FileRetryUnavailableError(
                "Processing could not be scheduled. Try again."
            ) from exc
        self._session.commit()
        return self._to_dto(row, attachments)

    def upload(
        self,
        *,
        project_id: UUID,
        filename: str,
        mime_type: str,
        data: bytes,
        actor: Actor,
        attributes: dict | None = None,
        chunking_strategy: dict | None = None,
        store_id: UUID | None = None,
        folder_id: UUID | None = None,
        action: str = "uploaded",
        reason: str | None = None,
        file_id: UUID | None = None,
    ) -> FileDTO:
        """Persist a new file row, attach it to a store, and enqueue ingest.

        ``folder_id``: if set, the file is placed inside that folder and its
        denormalized ``folder_path`` is set from the folder's path.
        """
        filename = single_line(filename)
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise UnsupportedFileTypeError(ext)

        max_bytes = get_settings().max_file_bytes
        if len(data) > max_bytes:
            raise FileTooLargeError(f"file exceeds max size of {max_bytes} bytes")

        # resolve target store
        if store_id is not None:
            store = self._stores.find_by_project_and_id(project_id, store_id)
        else:
            store = self._stores.get_default_for_project(project_id)
        if store is None:
            raise DefaultStoreMissingError(str(project_id))

        # resolve target folder for path denormalization
        folder_path = "/"
        archived_at = None
        if folder_id is not None:
            folder = self._folders.find_by_id(folder_id)
            if folder is None or folder.project_id != project_id:
                raise FolderNotFoundError(str(folder_id))
            folder_path = folder.path
            archived_at = folder.archived_at

        sha = hashlib.sha256(data).hexdigest()
        file_id = file_id or uuid4()
        storage_key = f"{project_id}/{file_id}"
        self._storage.put(storage_key, data, mime_type)
        file_row = File(
            id=file_id,
            project_id=project_id,
            folder_id=folder_id,
            folder_path=folder_path,
            filename=filename,
            mime_type=mime_type,
            byte_size=len(data),
            sha256=sha,
            storage_key=storage_key,
            source_type="direct_upload",
            archived_at=archived_at,
        )
        self._files.add(file_row)
        self._session.flush()  # populate file_row.id

        store_file = StoreFile(
            project_id=project_id,
            store_id=store.id,
            file_id=file_row.id,
            attributes=attributes or {},
            chunking_strategy=chunking_strategy or {},
            status="in_progress",
        )
        self._store_files.add(store_file)
        self._changes.record(
            project_id,
            actor,
            FileChange(
                file_row.id,
                filename,
                action,
                after_sha256=sha,
                reason=reason,
                version_key=(
                    self._save_version(file_row, data)
                    if ext in EDITABLE_DIRECT_UPLOAD_EXTENSIONS
                    else None
                ),
            ),
        )
        self._queue_ingest(store_file)
        self._session.commit()
        return self._to_dto(file_row, [store_file])

    def create_text_file(
        self,
        *,
        project_id: UUID,
        filename: str,
        content: str,
        actor: Actor,
        folder_id: UUID | None = None,
        reason: str | None = None,
        file_id: UUID | None = None,
    ) -> FileDTO:
        """Create a Markdown or text file. Unlike an upload, it refuses a name that
        is already taken in the folder. Commits the caller's changes with it."""
        # Held until `upload` commits, so two requests cannot both take the name.
        self._changes_repo.lock_project(project_id)
        filename = self.check_new_text_file(project_id, filename, folder_id)
        if actor.via == "agent":
            self._check_agent_file_limit(project_id, actor)
        return self.upload(
            project_id=project_id,
            filename=filename,
            mime_type=EDITABLE_TEXT_MIME_TYPES[_extension(filename)],
            data=content.encode("utf-8"),
            actor=actor,
            folder_id=folder_id,
            action="created",
            reason=reason,
            file_id=file_id,
        )

    def _check_agent_file_limit(self, project_id: UUID, actor: Actor) -> None:
        """Counted per person, so connecting another agent gives no extra files."""
        since = datetime.now(timezone.utc) - timedelta(hours=1)
        created = self._changes_repo.count_agent_created_files(
            project_id, actor.user_id, since=since
        )
        if created >= MAX_AGENT_FILES_PER_HOUR:
            raise AgentFileLimitError(
                f"agents can create at most {MAX_AGENT_FILES_PER_HOUR} files an hour in a "
                "project with one person's access"
            )

    def check_new_text_file(self, project_id: UUID, filename: str, folder_id: UUID | None) -> str:
        """Raise if `create_text_file` would refuse this name or folder now, else
        return the name it would use."""
        filename = _validate_filename(filename)
        if _extension(filename) not in EDITABLE_TEXT_MIME_TYPES:
            raise FileNameInvalidError("filename must end in .md or .txt")
        if folder_id is not None:
            folder = self._folders.find_by_id(folder_id)
            if folder is None or folder.project_id != project_id or folder.archived_at is not None:
                raise FolderNotFoundError("folder not found")
        existing = self._files.find_upload_by_name(project_id, folder_id, filename)
        if existing is not None:
            raise FileNameTakenError(existing)
        return filename

    def find_folder_by_path(self, project_id: UUID, display_path: str) -> UUID | None:
        """The active folder with this path, as people see it. None is the top level."""
        wanted = display_path.strip().strip("/")
        if not wanted:
            return None
        folders = self._folders.list_by_project(project_id, active_only=True)
        by_id = {folder.id: folder for folder in folders}
        matches = [
            folder.id
            for folder in folders
            if display_path_for_folder_id(folder.id, by_id).strip("/") == wanted
        ]
        if not matches:
            raise FolderNotFoundError(f"folder {display_path!r} not found")
        if len(matches) > 1:
            raise FolderNotFoundError(f"more than one folder has the path {display_path!r}")
        return matches[0]

    def list(
        self,
        project_id: UUID,
        *,
        folder_id: UUID | None = None,
        root_only: bool = False,
        active_only: bool = False,
    ) -> list[FileDTO]:
        """List files in the project. Three modes:

        - default (no filter): every file in the project (used by chat
          citations, search, and the file picker)
        - ``folder_id`` set: only files in that folder
        - ``root_only=True``: only files at project root (folder_id IS NULL).
          Mutually exclusive with ``folder_id``.
        """
        all_files = self._files.list_by_project(project_id, active_only=active_only)
        if folder_id is not None:
            files = [f for f in all_files if f.folder_id == folder_id]
        elif root_only:
            files = [f for f in all_files if f.folder_id is None]
        else:
            files = all_files
        labels = self._document_metadata.kinds_and_topics(project_id, [f.id for f in files])
        self._labels.update({f.id: labels.get(f.id, (None, [])) for f in files})
        self._load_public(files)
        attachments_by_file = self._store_files.list_by_files(project_id, [f.id for f in files])
        notes = self._notes.count_by_files(project_id, [f.id for f in files])
        return [self._to_dto(f, attachments_by_file[f.id], notes.get(f.id, 0)) for f in files]

    def get(self, project_id: UUID, file_id: UUID) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        attachments = self._store_files.list_by_file(project_id, file_id)
        return self._to_dto(row, attachments)

    def archive(self, project_id: UUID, file_id: UUID, *, actor: Actor) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        if row.archived_at is None:
            self._files.set_archived_at(row, datetime.now(timezone.utc))
            self._changes.record(project_id, actor, FileChange(row.id, row.filename, "archived"))
            self._session.commit()
            self._session.refresh(row)
        return self.get(project_id, file_id)

    def restore(self, project_id: UUID, file_id: UUID, *, actor: Actor) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        if row.archived_at is not None:
            self._files.set_archived_at(row, None)
            self._changes.record(project_id, actor, FileChange(row.id, row.filename, "unarchived"))
            self._session.commit()
            self._session.refresh(row)
        return self.get(project_id, file_id)

    def update_attributes(self, *, project_id: UUID, file_id: UUID, attributes: dict) -> FileDTO:
        """Updates the default attachment's attributes. (Multi-attachment editing
        is deferred until multi-store-per-project is real.)"""
        if self._files.get(project_id, file_id) is None:
            raise FileNotFoundError(str(file_id))
        attachments = self._store_files.list_by_file(project_id, file_id)
        if not attachments:
            raise FileNotFoundError(str(file_id))
        # update the attachment in the project's default store, falling back
        # to the first attachment if no default exists.
        default_store = self._stores.get_default_for_project(project_id)
        target = next(
            (a for a in attachments if default_store and a.store_id == default_store.id),
            attachments[0],
        )
        self._store_files.set_attributes(target.id, attributes)
        self._session.commit()
        return self.get(project_id, file_id)

    def update_metadata(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        actor: Actor,
        filename: str | None = None,
        folder_id: UUID | None = None,
        folder_id_provided: bool = False,
    ) -> FileDTO:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        if row.source_type != "direct_upload":
            raise FileMetadataUnsupportedError("connector-backed files are read-only")

        new_filename = row.filename if filename is None else _validate_filename(filename)
        if _extension(new_filename) != _extension(row.filename):
            raise FileNameInvalidError("rename cannot change the file extension")

        changes: list[FileChange] = []
        if new_filename != row.filename:
            details = {"from": row.filename, "to": new_filename}
            changes.append(FileChange(row.id, new_filename, "renamed", details=details))

        target_folder_id = row.folder_id
        target_folder_path = row.folder_path
        if folder_id_provided:
            target_folder_id = folder_id
            target_folder_path = "/"
            if folder_id is not None:
                folder = self._folders.find_by_id(folder_id)
                if folder is None or folder.project_id != project_id:
                    raise FolderNotFoundError(str(folder_id))
                target_folder_path = folder.path
                if folder.archived_at is not None:
                    if row.archived_at is None:
                        changes.append(FileChange(row.id, new_filename, "archived"))
                    self._files.set_archived_at(row, folder.archived_at)
            if target_folder_id != row.folder_id:
                details = {
                    "from": self.folder_display_path(project_id, row.folder_id),
                    "to": self.folder_display_path(project_id, target_folder_id),
                }
                changes.append(FileChange(row.id, new_filename, "moved", details=details))

        self._files.update_location_metadata(
            row,
            filename=new_filename,
            folder_id=target_folder_id,
            folder_path=target_folder_path,
        )
        self._changes.record(project_id, actor, *changes)
        self._session.commit()
        return self.get(project_id, file_id)

    def read(self, project_id: UUID, file_id: UUID) -> tuple[bytes, str, str]:
        """Fetch the original file bytes plus its filename and mime type.
        Used by the download endpoint. Storage backend is opaque — both local
        and GCS implement `.get(key) -> bytes`."""
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        data = self._storage.get(row.storage_key)
        return data, row.filename, row.mime_type

    def read_editable_text(self, project_id: UUID, file_id: UUID) -> tuple[str, str]:
        row = self._files.get(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        _ensure_editable_direct_upload(row)
        try:
            return self._storage.get(row.storage_key).decode("utf-8"), row.sha256
        except UnicodeDecodeError as e:
            raise EditableTextDecodeError(row.filename) from e

    def update_editable_text(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        content: str,
        expected_sha256: str,
        actor: Actor,
        reason: str | None = None,
        restored_from: int | None = None,
    ) -> FileDTO:
        """`restored_from` is the number of the change whose content this is."""
        staged = self.stage_editable_text(
            project_id=project_id,
            file_id=file_id,
            content=content,
            expected_sha256=expected_sha256,
            actor=actor,
            reason=reason,
            restored_from=restored_from,
        )
        self._session.commit()
        return self.finish_editable_text(staged)

    def stage_editable_text(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        content: str,
        expected_sha256: str,
        actor: Actor,
        suggestion: SuggestedUpdate | None = None,
        reason: str | None = None,
        restored_from: int | None = None,
    ) -> StagedText:
        """Write new content and its history without committing, so a caller can
        commit it together with the decision that caused it. After committing,
        pass the result to `finish_editable_text`.

        Saving unchanged content writes nothing. An applied suggestion is still
        recorded, because it is a decision."""
        row = self._files.lock(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        _ensure_editable_direct_upload(row)
        if row.sha256 != expected_sha256:
            raise FileConflictError("file changed since it was loaded")

        data = content.encode("utf-8")
        max_bytes = get_settings().max_file_bytes
        if len(data) > max_bytes:
            raise FileTooLargeError(f"file exceeds max size of {max_bytes} bytes")

        before_sha = row.sha256
        sha = hashlib.sha256(data).hexdigest()
        action = "edited"
        details: dict = {}
        if suggestion is not None:
            action = "suggestion_applied"
        elif restored_from is not None:
            action = "version_restored"
            details = {"from_number": restored_from}
        if sha == before_sha:
            if suggestion is not None:
                self._changes.record(
                    project_id,
                    actor,
                    FileChange(
                        row.id,
                        row.filename,
                        action,
                        before_sha256=before_sha,
                        after_sha256=sha,
                        suggestion=suggestion,
                        reason=reason,
                    ),
                )
            return StagedText(file=row, store_file=None)

        self._keep_unrecorded_content(row)
        version_key = self._save_version(row, data)
        self._files.update_content_metadata(row, sha256=sha, byte_size=len(data))
        store_file = self._renew_attachment(row)
        self._changes.record(
            project_id,
            actor,
            FileChange(
                row.id,
                row.filename,
                action,
                before_sha256=before_sha,
                after_sha256=sha,
                version_key=version_key,
                details=details,
                suggestion=suggestion,
                reason=reason,
            ),
        )
        self._queue_ingest(store_file)
        # Last, so a database error leaves the current content untouched.
        self._storage.put(row.storage_key, data, row.mime_type)
        return StagedText(file=row, store_file=store_file)

    def finish_editable_text(self, staged: StagedText) -> FileDTO:
        """What to answer after the commit."""
        if staged.store_file is None:
            return self.get(staged.file.project_id, staged.file.id)
        return self._to_dto(staged.file, [staged.store_file])

    def replace(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        filename: str,
        mime_type: str,
        data: bytes,
        actor: Actor,
        reason: str | None = None,
    ) -> FileDTO:
        """Put a new version in place of an uploaded file that Tride cannot edit. It keeps
        its name, folder and history. The old content is gone."""
        row = self._files.lock(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        extension = _extension(row.filename)
        if row.source_type != "direct_upload" or extension in EDITABLE_DIRECT_UPLOAD_EXTENSIONS:
            raise FileReplaceUnsupportedError("only uploaded files that Tride cannot edit")
        if _extension(filename) != extension:
            raise FileNameInvalidError(f"Choose a {extension} file.")
        max_bytes = get_settings().max_file_bytes
        if len(data) > max_bytes:
            raise FileTooLargeError(f"file exceeds max size of {max_bytes} bytes")
        before_sha, sha = row.sha256, hashlib.sha256(data).hexdigest()
        if sha == before_sha:
            raise FileConflictError("This is the same version of the file.")

        self._files.update_content_metadata(row, sha256=sha, byte_size=len(data))
        store_file = self._renew_attachment(row)
        self._changes.record(
            project_id,
            actor,
            FileChange(
                row.id,
                row.filename,
                "replaced",
                before_sha256=before_sha,
                after_sha256=sha,
                reason=reason,
            ),
            *remove_outdated_notes(self._notes, row),
        )
        # Last, so a database error leaves the current content untouched.
        self._storage.put(row.storage_key, data, mime_type)
        self._queue_ingest(store_file)
        self._session.commit()
        return self._to_dto(row, [store_file])

    def _queue_ingest(self, store_file: StoreFile) -> None:
        self._session.flush()
        self._queue.enqueue_with(self._session, "ingest_job", {"store_file_id": str(store_file.id)})

    def _renew_attachment(self, row: File) -> StoreFile:
        """Start over with the text of a file, keeping its settings."""
        attachments = self._store_files.list_by_file(row.project_id, row.id)
        default_store = self._stores.get_default_for_project(row.project_id)
        if default_store is None:
            raise DefaultStoreMissingError(str(row.project_id))
        previous = next(
            (a for a in attachments if a.store_id == default_store.id),
            attachments[0] if attachments else None,
        )
        store_file = StoreFile(
            project_id=row.project_id,
            store_id=default_store.id,
            file_id=row.id,
            attributes=dict(previous.attributes or {}) if previous is not None else {},
            chunking_strategy=dict(previous.chunking_strategy or {}) if previous else {},
            status="in_progress",
        )
        self._store_files.delete_all_for_file(row.project_id, row.id)
        self._store_files.add(store_file)
        return store_file

    def _save_version(self, row: File, data: bytes) -> str:
        """Store an immutable copy. The current content keeps its own key, so an
        older app version still reads and writes files correctly."""
        key = f"{row.project_id}/versions/{row.id}/{uuid4()}"
        self._storage.put(key, data, row.mime_type)
        return key

    def _keep_unrecorded_content(self, row: File) -> None:
        """Before overwriting content history does not have, save it uncredited.
        Covers files from before history existed, and edits by an older version."""
        latest = self._changes_repo.latest_version(row.project_id, row.id)
        if latest is not None and latest.after_sha256 == row.sha256:
            return
        data = self._storage.get(row.storage_key)
        self._changes.record(
            row.project_id,
            UNKNOWN_ACTOR,
            FileChange(
                row.id,
                row.filename,
                "baseline",
                after_sha256=row.sha256,
                version_key=self._save_version(row, data),
            ),
        )

    def delete(self, project_id: UUID, file_id: UUID, *, actor: Actor) -> None:
        """Delete the file and its saved versions. The record of who changed and
        deleted it stays."""
        row = self._files.lock(project_id, file_id)
        if row is None:
            raise FileNotFoundError(str(file_id))
        self._store_files.delete_all_for_file(project_id, file_id)
        version_keys = self._changes_repo.version_keys(project_id, file_id)
        self._changes_repo.clear_version_keys(project_id, file_id)
        self._changes.record(
            project_id,
            actor,
            FileChange(row.id, row.filename, "deleted", before_sha256=row.sha256),
        )
        for key in (*version_keys, row.storage_key):
            self._storage.delete(key)
        card_ids = [card.id for card in self._cards.list_by_files(project_id, [file_id])]
        self._files.delete(row)
        self._session.flush()
        CardService(self._session).remove_from_graph(card_ids)
        self._session.commit()

    def list_chunks(
        self,
        *,
        project_id: UUID,
        file_id: UUID,
        store_id: UUID | None = None,
        limit: int = 200,
        offset: int = 0,
        active_only: bool = False,
    ) -> list[ChunkPreviewDTO]:
        if self._files.get(project_id, file_id, active_only=active_only) is None:
            raise FileNotFoundError(str(file_id))
        rows = self._chunks.list_by_file(
            project_id, file_id, store_id, limit, offset, active_only=active_only
        )
        with_notes = [row.store_file_id for row in rows if row.file_note_id]
        texts = ordered_chunk_texts(self._chunks.list_notes(with_notes)) if with_notes else {}
        previews = [ChunkPreviewDTO.model_validate(r) for r in rows]
        return [p.model_copy(update={"content": texts.get(p.id, p.content)}) for p in previews]

    def get_chunk_context(
        self,
        *,
        project_id: UUID,
        chunk_id: UUID,
        window: int = 1,
        active_only: bool = False,
    ) -> list[ChunkPreviewDTO]:
        """Return the cited chunk plus its `±window` neighbours from the same
        StoreFile. Caller can identify the cited chunk by matching `chunk_id`
        in the returned list. Raises `ChunkNotFoundError` if the chunk is
        gone (file deleted or re-ingested under a new StoreFile)."""
        rows = self._chunks.find_around(project_id, chunk_id, window, active_only=active_only)
        if not rows:
            raise ChunkNotFoundError(str(chunk_id))
        return [ChunkPreviewDTO.model_validate(r) for r in rows]

    def _to_dto(
        self, file_row: File, attachments: list[StoreFile], note_count: int | None = None
    ) -> FileDTO:
        if note_count is None:
            counts = self._notes.count_by_files(file_row.project_id, [file_row.id])
            note_count = counts.get(file_row.id, 0)
        if file_row.id not in self._labels:
            found = self._document_metadata.kinds_and_topics(file_row.project_id, [file_row.id])
            self._labels[file_row.id] = found.get(file_row.id, (None, []))
        document_kind, topics = self._labels[file_row.id]
        if file_row.id not in self._public:
            self._load_public([file_row])
        source_type = getattr(file_row, "source_type", "direct_upload")
        folder_display_path = self._file_display_path(file_row)
        return FileDTO(
            id=file_row.id,
            project_id=file_row.project_id,
            folder_id=file_row.folder_id,
            folder_path=file_row.folder_path,
            folder_display_path=folder_display_path,
            filename=file_row.filename,
            mime_type=file_row.mime_type,
            byte_size=file_row.byte_size,
            sha256=file_row.sha256,
            storage_key=file_row.storage_key,
            source_type=source_type,
            source_provider=file_row.source_provider,
            external_id=file_row.external_id,
            created_at=file_row.created_at,
            archived_at=file_row.archived_at,
            attachments=[StoreFileDTO.model_validate(a) for a in attachments],
            tags=normalize_tags(topics),
            document_kind=document_kind,
            note_count=note_count,
            is_public=self._public[file_row.id],
        )

    def _load_public(self, files: list[File]) -> None:
        connected = [f.id for f in files if f.source_type != "direct_upload"]
        public = self._file_access.public_file_ids(connected) if connected else set()
        self._public.update({f.id: f.id in public for f in files})

    def list_file_origins(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, FileOrigin]:
        """Where passages come from, for many files at once. Files of another project are
        left out."""
        rows = self._files.find_many_by_ids(list(set(file_ids)))
        dates = self.list_file_dates(project_id, file_ids)
        return {
            row.id: FileOrigin(
                filename=row.filename,
                folder_path=self._file_display_path(row),
                source_type=row.source_type,
                source_provider=row.source_provider,
                dates=dates.get(row.id),
            )
            for row in rows
            if row.project_id == project_id
        }

    def list_file_dates(self, project_id: UUID, file_ids: list[UUID]) -> dict[UUID, str]:
        """What is known about the age of each file. Files without a date are left out."""
        ids = list(set(file_ids))
        documents = {
            row.file_id: row for row in self._document_metadata.list_by_file_ids(project_id, ids)
        }
        # A synced file changed when its source says so, not when Tride fetched it.
        changed = self._changes_repo.last_content_changes(project_id, ids)
        changed |= ConnectedSourceItemRepository(self._session).modified_at_by_files(ids)
        found: dict[UUID, str] = {}
        for file_id in ids:
            row = documents.get(file_id)
            dates = describe_dates(
                event_at=row.event_at if row else None,
                event_precision=row.event_precision if row else None,
                effective_at=row.effective_at if row else None,
                effective_precision=row.effective_precision if row else None,
                changed_at=changed.get(file_id),
            )
            if dates:
                found[file_id] = dates
        return found

    def _file_display_path(self, file_row: File) -> str:
        source_type = getattr(file_row, "source_type", "direct_upload")
        if source_type != "direct_upload" and file_row.folder_id is None:
            return file_row.folder_path or "/"
        return self.folder_display_path(file_row.project_id, file_row.folder_id)

    def folder_display_path(self, project_id: UUID, folder_id: UUID | None) -> str:
        if folder_id is None:
            return "/"
        if project_id not in self._folder_display_cache:
            folders = self._folders.list_by_project(project_id)
            by_id = {folder.id: folder for folder in folders}
            self._folder_display_cache[project_id] = {
                folder.id: display_path_for_folder_id(folder.id, by_id) for folder in folders
            }
        return self._folder_display_cache[project_id].get(folder_id, "/")


def _ensure_editable_direct_upload(file_row: File) -> None:
    if file_row.source_type != "direct_upload":
        raise EditableTextUnsupportedError("connector-backed files are read-only")
    if Path(file_row.filename).suffix.lower() not in EDITABLE_DIRECT_UPLOAD_EXTENSIONS:
        raise EditableTextUnsupportedError(file_row.filename)


def _validate_filename(filename: str) -> str:
    stripped = filename.strip()
    if not stripped:
        raise FileNameInvalidError("filename cannot be empty")
    if len(stripped) > _FILENAME_MAX:
        raise FileNameInvalidError(f"filename exceeds {_FILENAME_MAX} chars")
    if any(ch in stripped for ch in _FORBIDDEN_FILENAME_CHARS) or has_control_chars(stripped):
        raise FileNameInvalidError(
            "filename cannot contain '/', '\\\\', line breaks or control characters"
        )
    if _extension(stripped) not in ALLOWED_EXTENSIONS:
        raise FileNameInvalidError(
            f"File type {_extension(stripped) or 'no extension'!r} isn't supported. "
            f"Supported types: {SUPPORTED_TYPES_SUMMARY}."
        )
    return stripped


def _extension(filename: str) -> str:
    return Path(filename).suffix.lower()
