"""Every change to a file records who made it, through what, and what it produced."""

from __future__ import annotations

import difflib
import sqlite3
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

import api.services.file_service as file_service
import api.services.project_change_service as project_change_service
from api import mcp_server
from api.services import (
    FileService,
    FolderService,
    ProjectChangeNotFoundError,
    ProjectChangeService,
    SuggestedUpdateService,
)
from api.services.file_service import FileConflictError
from engine.models import (
    DocumentMetadata,
    File,
    Folder,
    OAuthClient,
    Project,
    ProjectChange,
    Store,
    StoreFile,
    SuggestedUpdate,
    User,
)
from engine.repositories import ProjectChangeRepository
from engine.services import Actor, ChangeRecorder, FileChange
from engine.storage.local import LocalDiskStorage


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


# FolderRepository archives a subtree with raw SQL, which skips SQLAlchemy's types.
sqlite3.register_adapter(UUID, lambda value: value.hex)


@pytest.fixture
def env(monkeypatch, tmp_path):
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    for model in (
        User, Project, OAuthClient, Store, Folder, File, StoreFile,
        DocumentMetadata, SuggestedUpdate, ProjectChange,
    ):  # fmt: skip
        model.__table__.create(engine)
    storage = LocalDiskStorage(str(tmp_path))
    queued: list = []
    monkeypatch.setattr(file_service, "get_file_storage", lambda: storage)
    monkeypatch.setattr(project_change_service, "get_file_storage", lambda: storage)
    monkeypatch.setattr(
        file_service,
        "get_queue",
        lambda: SimpleNamespace(enqueue=lambda name, payload: queued.append(name)),
    )
    with Session(engine, expire_on_commit=False) as session:
        alex = User(id=uuid4(), email="alex@example.com", name="Alex")
        sam = User(id=uuid4(), email="sam@example.com", name=None)
        session.add_all([alex, sam])
        session.flush()
        project = Project(id=uuid4(), name="P", slug="p", created_by_user_id=alex.id)
        session.add(project)
        session.flush()
        session.add(
            Store(
                id=uuid4(),
                project_id=project.id,
                name="Default",
                embedding_dim=768,
                is_default=True,
            )
        )
        session.add(
            OAuthClient(client_id="client-1", client_metadata={"client_name": "Claude Code"})
        )
        session.commit()
        yield SimpleNamespace(
            session=session,
            storage=storage,
            queued=queued,
            project=project.id,
            alex=Actor.web(alex.id),
            sam=Actor.web(sam.id),
            agent=Actor.agent(alex.id, "client-1"),
            files=FileService(session),
            changes=lambda: ProjectChangeRepository(session).list_by_project(project.id),
        )
    engine.dispose()


def _upload(env, text: str = "one\n", name: str = "notes.md", **kwargs):
    return env.files.upload(
        project_id=env.project,
        filename=name,
        mime_type="text/markdown",
        data=text.encode(),
        actor=env.alex,
        **kwargs,
    )


def _edit(env, file, content: str, actor: Actor):
    return env.files.update_editable_text(
        project_id=env.project,
        file_id=file.id,
        content=content,
        expected_sha256=file.sha256,
        actor=actor,
    )


def _suggest(env, file, old: str, new: str) -> SuggestedUpdate:
    patch = "".join(
        difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/notes.md", "b/notes.md")
    )
    return SuggestedUpdateService(env.session).create(
        project_id=env.project,
        target_file_id=file.id,
        title="Fix the date",
        problem="Old date",
        patch=patch,
        rationale="The contract says so.",
        source_client_id="client-1",
        source_user_id=env.agent.user_id,
    )


def _versions(env) -> list[bytes | None]:
    return [env.storage.get(c.version_key) if c.version_key else None for c in env.changes()]


def test_upload_and_edits_save_each_version_with_its_author(env) -> None:
    file = _upload(env)
    file = _edit(env, file, "two\n", env.agent)
    _edit(env, file, "three\n", env.sam)

    changes = env.changes()
    assert [(c.number, c.action, c.via) for c in changes] == [
        (1, "uploaded", "web"),
        (2, "edited", "agent"),
        (3, "edited", "web"),
    ]
    assert [(c.actor_user_id, c.actor_name, c.client_name) for c in changes] == [
        (env.alex.user_id, "Alex", None),
        (env.alex.user_id, "Alex", "Claude Code"),
        # No name on the account: left empty, and the email is not copied.
        (env.sam.user_id, None, None),
    ]
    assert _versions(env) == [b"one\n", b"two\n", b"three\n"]
    assert [c.before_sha256 for c in changes[1:]] == [c.after_sha256 for c in changes[:-1]]
    assert all(c.reason is None for c in changes)


def test_first_edit_of_an_older_file_keeps_its_content_uncredited(env) -> None:
    file = _upload(env)
    env.session.query(ProjectChange).delete()
    env.session.commit()

    _edit(env, file, "two\n", env.alex)

    assert [(c.action, c.via, c.actor_user_id) for c in env.changes()] == [
        ("baseline", "unknown", None),
        ("edited", "web", env.alex.user_id),
    ]
    assert _versions(env) == [b"one\n", b"two\n"]


def test_unchanged_content_is_not_a_change(env) -> None:
    file = _upload(env)
    _edit(env, file, "one\n", env.alex)
    assert [c.action for c in env.changes()] == ["uploaded"]
    assert env.queued == ["ingest_job"]


def test_applied_suggestion_separates_proposer_from_decider(env) -> None:
    file = _upload(env)
    suggestion = _suggest(env, file, "one\n", "two\n")

    result = SuggestedUpdateService(env.session).apply(
        project_id=env.project, suggested_update_id=suggestion.id, actor=env.sam
    )

    assert result.status == "resolved"
    change = env.changes()[-1]
    assert (change.action, change.via) == ("suggestion_applied", "web")
    assert change.actor_user_id == env.sam.user_id
    assert (change.proposed_by_name, change.proposed_client_name) == ("Alex", "Claude Code")
    assert change.proposal_title == "Fix the date"
    assert change.proposal_rationale == "The contract says so."
    # The proposer's reasoning is not presented as the decider's.
    assert change.reason is None
    assert _versions(env)[-1] == b"two\n"
    assert env.queued == ["ingest_job", "ingest_job"]


def test_dismissal_records_the_decider_once_and_survives_deletion(env) -> None:
    file = _upload(env)
    suggestion = _suggest(env, file, "one\n", "two\n")
    service = SuggestedUpdateService(env.session)
    for _ in range(2):
        service.set_status(
            project_id=env.project,
            suggested_update_id=suggestion.id,
            status="dismissed",
            actor=env.sam,
        )
    env.files.delete(env.project, file.id, actor=env.alex)

    assert env.session.get(SuggestedUpdate, suggestion.id) is None
    changes = env.changes()
    assert [c.action for c in changes] == ["uploaded", "suggestion_dismissed", "deleted"]
    assert changes[1].proposal_title == "Fix the date"
    assert changes[1].actor_user_id == env.sam.user_id


def test_failed_apply_records_nothing(env) -> None:
    file = _upload(env)
    suggestion = _suggest(env, file, "one\n", "two\n")
    _edit(env, file, "changed\n", env.alex)

    with pytest.raises(FileConflictError):
        SuggestedUpdateService(env.session).apply(
            project_id=env.project, suggested_update_id=suggestion.id, actor=env.sam
        )
    env.session.rollback()
    assert [c.action for c in env.changes()] == ["uploaded", "edited"]


def test_failed_recording_leaves_the_file_unchanged(env, monkeypatch) -> None:
    file = _upload(env)

    def fail(self, project_id):
        raise RuntimeError("database unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(ProjectChangeRepository, "next_number", fail)
        with pytest.raises(RuntimeError):
            _edit(env, file, "two\n", env.alex)
        env.session.rollback()

    assert env.files.read_editable_text(env.project, file.id) == ("one\n", file.sha256)
    assert [c.action for c in env.changes()] == ["uploaded"]


def test_delete_removes_saved_content_but_keeps_the_record(env) -> None:
    file = _upload(env)
    _edit(env, file, "two\n", env.alex)
    keys = [c.version_key for c in env.changes()]

    env.files.delete(env.project, file.id, actor=env.sam)

    env.session.expire_all()
    changes = env.changes()
    assert [c.action for c in changes] == ["uploaded", "edited", "deleted"]
    assert changes[-1].actor_user_id == env.sam.user_id
    assert changes[-1].filename == "notes.md"
    assert all(c.version_key is None for c in changes)
    for key in keys:
        with pytest.raises(FileNotFoundError):
            env.storage.get(key)


def test_rename_move_and_archive(env) -> None:
    file = _upload(env)
    folders = FolderService(env.session)
    folder = folders.create(project_id=env.project, parent_folder_id=None, name="Specs")
    env.files.update_metadata(
        project_id=env.project,
        file_id=file.id,
        actor=env.alex,
        filename="plan.md",
        folder_id=folder.id,
        folder_id_provided=True,
    )
    # Saving the same name and folder again is not a change.
    env.files.update_metadata(
        project_id=env.project, file_id=file.id, actor=env.alex, filename="plan.md"
    )
    env.files.archive(env.project, file.id, actor=env.alex)
    env.files.restore(env.project, file.id, actor=env.sam)

    changes = env.changes()[1:]
    assert [(c.action, c.details) for c in changes] == [
        ("renamed", {"from": "notes.md", "to": "plan.md"}),
        ("moved", {"from": "/", "to": "/Specs/"}),
        ("archived", {}),
        ("unarchived", {}),
    ]
    assert changes[-1].actor_user_id == env.sam.user_id


def test_folder_actions_record_every_affected_file(env) -> None:
    folders = FolderService(env.session)
    folder = folders.create(project_id=env.project, parent_folder_id=None, name="Specs")
    first = _upload(env, name="a.md", folder_id=folder.id)
    _upload(env, name="b.md", folder_id=folder.id)
    env.files.archive(env.project, first.id, actor=env.alex)

    folders.archive(project_id=env.project, folder_id=folder.id, actor=env.sam)
    folders.restore(project_id=env.project, folder_id=folder.id, actor=env.sam)
    folders.delete(project_id=env.project, folder_id=folder.id, actor=env.sam)

    recorded = [(c.action, c.filename) for c in env.changes()[3:]]
    # a.md was already archived, so the folder did not archive it again.
    assert recorded[0] == ("archived", "b.md")
    assert sorted(recorded[1:3]) == [("unarchived", "a.md"), ("unarchived", "b.md")]
    assert sorted(recorded[3:]) == [("deleted", "a.md"), ("deleted", "b.md")]


def test_history_survives_account_deletion_and_sync_has_no_person(env) -> None:
    file = _upload(env)
    _edit(env, file, "two\n", env.sam)
    ChangeRecorder(env.session).record(
        env.project,
        Actor.sync("google_drive"),
        FileChange(uuid4(), "Plan.docx", "synced", after_sha256="b" * 64),
    )
    env.session.delete(env.session.get(User, env.sam.user_id))
    env.session.commit()
    env.session.expire_all()

    edited, synced = env.changes()[1:]
    assert (edited.action, edited.actor_user_id) == ("edited", None)
    assert (synced.via, synced.actor_user_id, synced.actor_name) == ("sync", None, None)
    assert synced.client_name == "Google Drive"


def test_mcp_changes_are_credited_to_the_agent() -> None:
    user_id = uuid4()
    token = SimpleNamespace(user_id=user_id, client_id="client-1")
    assert mcp_server._current_agent(token) == Actor.agent(user_id, "client-1")
    with pytest.raises(ValueError, match="user binding"):
        mcp_server._current_agent(SimpleNamespace(client_id="client-1"))


def _history(env) -> ProjectChangeService:
    return ProjectChangeService(env.session)


def test_restore_adds_a_version_and_checks_for_conflicts(env) -> None:
    file = _upload(env)
    old_sha = file.sha256
    file = _edit(env, file, "two\n", env.alex)

    with pytest.raises(FileConflictError):
        _history(env).restore(
            project_id=env.project, number=1, expected_sha256=old_sha, actor=env.sam
        )
    env.session.rollback()
    restored = _history(env).restore(
        project_id=env.project,
        number=1,
        expected_sha256=file.sha256,
        actor=env.sam,
        reason="The edit was a mistake",
    )

    assert restored == ("one\n", old_sha)
    assert env.files.read_editable_text(env.project, file.id) == ("one\n", old_sha)
    changes = env.changes()
    assert [c.action for c in changes] == ["uploaded", "edited", "version_restored"]
    assert changes[-1].details == {"from_number": 1}
    assert changes[-1].reason == "The edit was a mistake"
    assert changes[-1].actor_user_id == env.sam.user_id


def test_content_compares_a_change_with_what_it_replaced(env) -> None:
    file = _upload(env)
    file = _edit(env, file, "two\n", env.alex)
    env.files.archive(env.project, file.id, actor=env.alex)
    history = _history(env)

    first, second = history.content(env.project, 1), history.content(env.project, 2)
    assert (first.before, first.after, first.before_missing) == (None, "one\n", False)
    assert (second.before, second.after, second.before_missing) == ("one\n", "two\n", False)
    # Archiving saved no content. Another project's member finds nothing either.
    for project_id, number in ((env.project, 3), (env.project, 99), (uuid4(), 1)):
        with pytest.raises(ProjectChangeNotFoundError):
            history.content(project_id, number)
    env.files.delete(env.project, file.id, actor=env.alex)
    with pytest.raises(ProjectChangeNotFoundError):
        history.content(env.project, 1)


def test_missing_earlier_content_is_reported_not_shown_as_empty(env) -> None:
    file = _upload(env)
    _edit(env, file, "two\n", env.alex)
    env.session.query(ProjectChange).filter_by(number=1).delete()
    env.session.commit()

    content = _history(env).content(env.project, 2)
    assert (content.before, content.before_missing) == (None, True)


def test_list_pages_newest_first_and_filters(env) -> None:
    file = _upload(env)
    other = _upload(env, "other\n", name="other.md")
    suggestion = _suggest(env, file, "one\n", "two\n")
    SuggestedUpdateService(env.session).set_status(
        project_id=env.project,
        suggested_update_id=suggestion.id,
        status="dismissed",
        actor=env.sam,
        reason="  Already fixed  ",
    )
    history = _history(env)

    first = history.list(env.project, limit=2)
    assert [c.number for c in first.changes] == [3, 2]
    last = history.list(env.project, limit=2, before_number=first.next_before_number)
    assert [c.number for c in last.changes] == [1]
    assert last.next_before_number is None
    assert [c.number for c in history.list(env.project, limit=9, file_id=other.id).changes] == [2]
    (decision,) = history.list(env.project, limit=9, decisions_only=True).changes
    assert (decision.action, decision.reason) == ("suggestion_dismissed", "Already fixed")
    assert history.list(uuid4(), limit=9).changes == []


def test_reason_is_saved_only_when_given(env) -> None:
    file = _upload(env)
    for content, reason in (("two\n", "Agreed with the client"), ("three\n", "   ")):
        file = env.files.update_editable_text(
            project_id=env.project,
            file_id=file.id,
            content=content,
            expected_sha256=file.sha256,
            actor=env.alex,
            reason=reason,
        )
    assert [c.reason for c in env.changes()] == [None, "Agreed with the client", None]
