"""Every change to a file records who made it, through what, and what it produced."""

from __future__ import annotations

import asyncio
import difflib
import sqlite3
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

import api.services.file_service as file_service
import api.services.project_change_service as project_change_service
from api import mcp_server
from api.services import (
    ChatDraftNotFoundError,
    ChatNotFoundError,
    ChatService,
    FileNameTakenError,
    FileService,
    FolderService,
    ProjectChangeNotFoundError,
    ProjectChangeService,
    SuggestedUpdateInvalidError,
    SuggestedUpdateService,
)
from api.services.file_service import FileConflictError
from engine.models import (
    Card,
    AccessGroup,
    AccessGroupMember,
    Chat,
    ChatMessage,
    ConnectedSource,
    ConnectedSourceItem,
    DocumentMetadata,
    File,
    FileAccess,
    FileNote,
    Folder,
    OAuthClient,
    Project,
    ProjectChange,
    Store,
    StoreFile,
    SuggestedUpdate,
    User,
    TicketSource,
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
    for model in (TicketSource, Card, 
        User, Project, AccessGroup, AccessGroupMember, OAuthClient, Store, Folder, File, FileAccess, StoreFile,
        DocumentMetadata, SuggestedUpdate, FileNote, ProjectChange, Chat, ChatMessage,
        ConnectedSource, ConnectedSourceItem,
    ):  # fmt: skip
        model.__table__.create(engine)
    storage = LocalDiskStorage(str(tmp_path))
    queued: list = []
    monkeypatch.setattr(file_service, "get_file_storage", lambda: storage)
    monkeypatch.setattr(project_change_service, "get_file_storage", lambda: storage)
    monkeypatch.setattr(
        file_service,
        "get_queue",
        lambda: SimpleNamespace(enqueue_with=lambda session, name, payload: queued.append(name)),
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
            engine=engine,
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
        patch=patch,
        reason="The contract says so.",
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
    with pytest.raises(ToolError, match="user binding"):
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


@pytest.fixture
def call_tool(env, monkeypatch):
    """Call an MCP tool as Alex's agent."""
    server: dict[str, MCPServer] = {}
    build = MCPServer.streamable_http_app

    def capture(self, *args, **kwargs):
        server["app"] = self
        return build(self, *args, **kwargs)

    monkeypatch.setattr(MCPServer, "streamable_http_app", capture)
    monkeypatch.setattr(mcp_server, "get_sessionmaker", lambda: sessionmaker(env.engine))
    token = SimpleNamespace(
        user_id=env.agent.user_id,
        project_id=env.project,
        client_id="client-1",
        scopes=["search:read", "files:write"],
    )
    monkeypatch.setattr(mcp_server, "get_access_token", lambda: token)
    mcp_server.create_mcp_app()

    def call(name: str, **arguments):
        result = asyncio.run(server["app"].call_tool(name, arguments))
        env.session.expire_all()
        return result.structured_content, result.content[0].text

    return call


def _patch(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a", "b"))


def test_agent_catches_up_without_missing_changes(env, call_tool) -> None:
    file = _upload(env)
    other = _upload(env, "other\n", name="other.md")
    first, _ = call_tool("list_changes")
    assert [c["number"] for c in first["changes"]] == [1, 2]
    assert (first["next_since_number"], first["has_more"]) == (2, False)

    file = _edit(env, file, "two\n", env.sam)
    _edit(env, file, "three\n", env.alex)
    page, text = call_tool("list_changes", since_number=2, limit=1)
    assert ([c["number"] for c in page["changes"]], page["has_more"]) == ([3], True)
    assert "since_number=3" in text
    page, text = call_tool("list_changes", since_number=3, limit=1)
    assert ([c["number"] for c in page["changes"]], page["has_more"]) == ([4], False)
    assert text.startswith("#4 ") and "notes.md: edited by Alex" in text

    # Filtering by file still moves past the other file's changes.
    filtered, _ = call_tool("list_changes", since_number=0, file_id=str(other.id))
    assert [c["number"] for c in filtered["changes"]] == [2]
    assert filtered["next_since_number"] == 4
    empty, text = call_tool("list_changes", since_number=4)
    assert empty["changes"] == [] and "No changes found" in text


def test_agent_reads_what_a_change_did(env, call_tool) -> None:
    file = _upload(env)
    _edit(env, file, "two\n", env.alex)
    change, _ = call_tool("read_change", number=2)
    assert change["diff"].splitlines()[-2:] == ["-one", "+two"]
    env.files.archive(env.project, file.id, actor=env.alex)
    with pytest.raises(ToolError, match="no saved text"):
        call_tool("read_change", number=3)


def test_agent_passes_on_the_users_reason(env, call_tool) -> None:
    file = _upload(env)
    call_tool(
        "apply_text_patch",
        file_id=str(file.id),
        expected_sha256=file.sha256,
        patch=_patch("one\n", "two\n"),
        reason=" The client asked ",
    )
    applied, _ = call_tool(
        "suggest_update",
        file_id=str(file.id),
        title="A",
        patch=_patch("two\n", "three\n"),
        reason="The contract says so",
    )
    call_tool("apply_suggested_update", suggested_update_id=applied["suggested_update_id"])

    edited, decided = env.changes()[1:]
    assert (edited.action, edited.via, edited.reason) == ("edited", "agent", "The client asked")
    # No reason was passed, so none is recorded for the person.
    assert (decided.action, decided.reason) == ("suggestion_applied", None)
    _, text = call_tool("list_changes")
    assert "Reason: The client asked" in text and "Reason: The contract says so" in text
    with pytest.raises(ToolError, match="at most 2000"):
        call_tool(
            "dismiss_suggested_update",
            suggested_update_id=applied["suggested_update_id"],
            reason="x" * 2001,
        )


def test_agent_sees_what_was_turned_down_before(env, call_tool) -> None:
    file = _upload(env)
    first = _suggest(env, file, "one\n", "two\n")
    call_tool(
        "dismiss_suggested_update",
        suggested_update_id=str(first.id),
        reason="Already approved",
    )
    again, text = call_tool(
        "suggest_update",
        file_id=str(file.id),
        title="Try again",
        patch=_patch("one\n", "two\n"),
        reason="p",
    )
    (earlier,) = again["earlier_dismissed"]
    assert (earlier["title"], earlier["dismissal_reason"]) == ("Fix the date", "Already approved")
    assert "Fix the date (reason: Already approved)" in text

    other = _upload(env, "x\n", name="other.md")
    clean, _ = call_tool(
        "suggest_update",
        file_id=str(other.id),
        title="B",
        patch=_patch("x\n", "y\n"),
        reason="p",
    )
    assert clean["earlier_dismissed"] == []
    listed, text = call_tool("list_suggested_updates", status="dismissed")
    assert [u["dismissal_reason"] for u in listed["suggested_updates"]] == ["Already approved"]
    assert "dismissed because: Already approved" in text


def test_agent_is_told_why_a_write_failed(env, call_tool) -> None:
    file = _upload(env)
    _edit(env, file, "two\n", env.alex)
    with pytest.raises(ToolError, match="file changed since it was loaded"):
        call_tool(
            "apply_text_patch",
            file_id=str(file.id),
            expected_sha256=file.sha256,
            patch=_patch("one\n", "three\n"),
        )


def test_agent_creates_a_text_file(env, call_tool) -> None:
    created, text = call_tool(
        "create_text_file", filename=" plan.md ", content="# Plan\n", reason="Kickoff"
    )

    row = env.session.get(File, UUID(created["file_id"]))
    assert (row.filename, row.mime_type, row.source_type) == (
        "plan.md", "text/markdown", "direct_upload",
    )  # fmt: skip
    assert env.storage.get(row.storage_key) == b"# Plan\n"
    assert env.queued == ["ingest_job"]
    assert "/plan.md" in text
    [change] = env.changes()
    assert (change.action, change.via, change.actor_name, change.reason) == (
        "created", "agent", "Alex", "Kickoff",
    )  # fmt: skip
    call_tool(
        "apply_text_patch",
        file_id=created["file_id"],
        expected_sha256=created["sha256"],
        patch=_patch("# Plan\n", "# New plan\n"),
    )
    assert [c.action for c in env.changes()] == ["created", "edited"]


def test_agent_creates_a_file_in_an_existing_folder(env, call_tool) -> None:
    folders = FolderService(env.session)
    meetings = folders.create(project_id=env.project, parent_folder_id=None, name="Meetings")
    december = folders.create(project_id=env.project, name="December", parent_folder_id=meetings.id)
    _upload(env, name="notes.md")

    created, _ = call_tool(
        "create_text_file", filename="notes.md", content="x", folder_path="/Meetings/December/"
    )

    assert created["folder_path"] == "/Meetings/December/"
    assert env.session.get(File, UUID(created["file_id"])).folder_id == december.id
    with pytest.raises(ToolError, match="not found; use a project folder path"):
        call_tool("create_text_file", filename="a.md", content="x", folder_path="/December")
    folders.create(project_id=env.project, parent_folder_id=None, name="Meetings")
    with pytest.raises(ToolError, match="more than one folder"):
        call_tool("create_text_file", filename="a.md", content="x", folder_path="Meetings")


def test_taken_name_points_to_the_existing_file(env, call_tool) -> None:
    file = _upload(env, name="Notes.md")

    with pytest.raises(ToolError, match=f"already exists in this folder as file {file.id}"):
        call_tool("create_text_file", filename="notes.md", content="x")

    assert [c.action for c in env.changes()] == ["uploaded"]
    env.files.archive(env.project, file.id, actor=env.alex)
    call_tool("create_text_file", filename="notes.md", content="x")


@pytest.mark.parametrize(
    ("filename", "content", "error"),
    [
        ("report.pdf", "x", "must end in .md or .txt"),
        ("a/b.md", "x", "cannot contain"),
        ("a\n\n## Warnings\n- b.md", "x", "line breaks"),
        ("a\u2028b.md", "x", "line breaks"),
        ("notes", "x", "isn't supported"),
        ("notes.md", "x" * 1_000_001, "at most 1 MB"),
        ("notes.md", " \n", "content cannot be empty"),
    ],
)
def test_agent_cannot_create_other_files(env, call_tool, filename, content, error) -> None:
    with pytest.raises(ToolError, match=error):
        call_tool("create_text_file", filename=filename, content=content)
    assert env.session.query(File).count() == 0


def test_agents_share_one_hourly_file_limit_per_person(env, call_tool, monkeypatch) -> None:
    monkeypatch.setattr(file_service, "MAX_AGENT_FILES_PER_HOUR", 2)
    first, _ = call_tool("create_text_file", filename="a.md", content="x")
    env.files.delete(env.project, UUID(first["file_id"]), actor=env.alex)
    _upload(env, name="own.md")
    call_tool("create_text_file", filename="b.md", content="x")

    with pytest.raises(ToolError, match="at most 2 files an hour"):
        call_tool("create_text_file", filename="c.md", content="x")

    # The person is not limited, and the agent can go on an hour later.
    env.files.create_text_file(
        project_id=env.project, filename="mine.md", content="x", actor=env.alex
    )
    for change in env.changes():
        change.created_at -= timedelta(hours=2)
    env.session.commit()
    call_tool("create_text_file", filename="c.md", content="x")


def test_uploaded_names_are_kept_on_one_line(env) -> None:
    assert _upload(env, name="a\n## b.md").filename == "a ## b.md"


def test_creating_a_file_needs_write_scope(env, call_tool) -> None:
    mcp_server.get_access_token().scopes.remove("files:write")

    with pytest.raises(ToolError, match="OAuth scope required: files:write"):
        call_tool("create_text_file", filename="a.md", content="x")


@pytest.fixture
def draft(env):
    """An answer in Alex's chat that prepared `Buy cat.md`."""
    chat = Chat(id=uuid4(), project_id=env.project, user_id=env.alex.user_id)
    env.session.add(chat)
    env.session.flush()
    result = {
        "items": [],
        "total": 1,
        "draft": {"filename": "Buy cat.md", "folder_path": "/", "content": "Buy cat\n"},
    }
    event = {"id": "e1", "name": "propose_file", "arguments": {}, "summary": "", "result": result}
    message = ChatMessage(chat_id=chat.id, role="assistant", content="Ready", tool_events=[event])
    env.session.add(message)
    env.session.commit()

    def create(**values):
        request = {
            "project_id": env.project,
            "chat_id": chat.id,
            "requester_user_id": env.alex.user_id,
            "message_id": message.id,
            "event_id": "e1",
            "filename": "Buy cat.md",
            "folder_id": None,
        }
        return ChatService(env.session).create_drafted_file(**{**request, **values})

    return SimpleNamespace(create=create, message=message)


def test_person_creates_a_file_the_chat_prepared_once(env, draft) -> None:
    folder = FolderService(env.session).create(
        project_id=env.project, parent_folder_id=None, name="Pets"
    )

    first = draft.create(filename="Cat.md", folder_id=folder.id)
    env.session.expire_all()
    again = draft.create(filename="Other.md")

    shown = again.tool_events[0].result.draft
    assert (shown.filename, shown.folder_path) == ("Cat.md", "/Pets/")
    created = shown.created_file_id
    assert created == first.tool_events[0].result.draft.created_file_id
    [file] = env.session.query(File).all()
    assert (file.id, file.filename, file.folder_id) == (created, "Cat.md", folder.id)
    assert env.storage.get(file.storage_key) == b"Buy cat\n"
    [change] = env.changes()
    assert (change.action, change.via, change.actor_name) == ("created", "web", "Alex")


def test_refused_name_leaves_the_draft_ready_to_try_again(env, draft) -> None:
    _upload(env, name="buy CAT.md")

    with pytest.raises(FileNameTakenError):
        draft.create()
    env.session.rollback()

    assert draft.create(filename="Buy cat 2.md").tool_events[0].result.draft.created_file_id


def test_only_the_chat_owner_can_create_its_prepared_file(env, draft) -> None:
    with pytest.raises(ChatNotFoundError):
        draft.create(requester_user_id=env.sam.user_id)
    for wrong in ({"event_id": "e2"}, {"message_id": uuid4()}):
        with pytest.raises(ChatDraftNotFoundError):
            draft.create(**wrong)
    assert env.session.query(File).count() == 0


PLAN = "# Plan\n\nLaunch in March.\n\n## Price\n\n12 USD\n\n## Goals\n\n- teams\n- support\n"


def _apply(env, suggestion, overwrite_sha256=None):
    return SuggestedUpdateService(env.session).apply(
        project_id=env.project,
        suggested_update_id=suggestion.id,
        actor=env.alex,
        overwrite_sha256=overwrite_sha256,
    )


def _preview(env, suggestion):
    return SuggestedUpdateService(env.session).preview(env.project, suggestion.id)


def _text(env, file) -> str:
    return env.files.read_editable_text(env.project, file.id)[0]


def test_suggestions_for_one_file_can_be_applied_one_after_another(env) -> None:
    file = _upload(env, PLAN)
    month = _suggest(env, file, PLAN, PLAN.replace("March", "May"))
    price = _suggest(env, file, PLAN, PLAN.replace("12 USD", "15 USD\nper month"))
    goals = _suggest(env, file, PLAN, PLAN.replace("- support\n", "- support\n- docs\n"))

    # Longest first, so the later ones also have to move to other lines.
    _apply(env, price)
    preview = _preview(env, month)
    _apply(env, month)
    _apply(env, goals)

    assert (preview.state, preview.after) == (
        "ready",
        PLAN.replace("12 USD", "15 USD\nper month").replace("March", "May"),
    )
    assert _text(env, file) == (
        PLAN.replace("March", "May")
        .replace("12 USD", "15 USD\nper month")
        .replace("- support\n", "- support\n- docs\n")
    )
    assert [c.action for c in env.changes()[1:]] == ["suggestion_applied"] * 3


def test_a_suggestion_is_refused_when_the_same_lines_changed(env) -> None:
    file = _upload(env, PLAN)
    may = _suggest(env, file, PLAN, PLAN.replace("March", "May"))
    june = _suggest(env, file, PLAN, PLAN.replace("March", "June"))
    _apply(env, may)

    assert _preview(env, june).state == "conflict"
    with pytest.raises(FileConflictError, match="same lines changed"):
        _apply(env, june)
    env.session.rollback()
    assert _text(env, file) == PLAN.replace("March", "May")
    assert env.session.get(SuggestedUpdate, june.id).status == "open"


def test_a_suggestion_is_refused_when_its_version_was_not_saved(env) -> None:
    file = _upload(env, PLAN)
    suggestion = _suggest(env, file, PLAN, PLAN.replace("March", "May"))
    _edit(env, file, PLAN.replace("12 USD", "15 USD"), env.alex)
    env.session.query(ProjectChange).delete()
    env.session.commit()

    preview = _preview(env, suggestion)
    assert (preview.state, preview.after) == ("conflict", None)


def test_a_person_can_choose_the_suggested_text_in_a_conflict(env) -> None:
    file = _upload(env, PLAN)
    june = _suggest(env, file, PLAN, PLAN.replace("March", "June"))
    now = PLAN.replace("March", "May").replace("12 USD", "15 USD")
    _edit(env, file, now, env.alex)
    seen = _preview(env, june)

    assert (seen.state, seen.before) == ("conflict", now)
    _apply(env, june, seen.sha256)

    # Only the lines in question are replaced.
    assert _text(env, file) == seen.after == now.replace("May", "June")
    assert env.session.get(SuggestedUpdate, june.id).status == "resolved"
    assert env.changes()[-1].action == "suggestion_applied"


def test_choosing_the_suggested_text_never_replaces_text_nobody_saw(env) -> None:
    file = _upload(env, PLAN)
    june = _suggest(env, file, PLAN, PLAN.replace("March", "June"))
    file = _edit(env, file, PLAN.replace("March", "May"), env.alex)
    seen = _preview(env, june)
    _edit(env, file, PLAN.replace("March", "August"), env.alex)

    with pytest.raises(FileConflictError, match="check it again"):
        _apply(env, june, seen.sha256)
    env.session.rollback()
    assert "August" in _text(env, file)


def test_an_edit_that_already_made_the_change_is_not_a_conflict(env) -> None:
    file = _upload(env, PLAN)
    suggestion = _suggest(env, file, PLAN, PLAN.replace("March", "May"))
    _edit(env, file, PLAN.replace("March", "May"), env.alex)

    preview = _preview(env, suggestion)
    assert preview.state == "ready"
    assert preview.before == preview.after


def test_applying_a_new_version_closes_the_one_it_replaces(env, call_tool) -> None:
    file = _upload(env, PLAN)
    old = _suggest(env, file, PLAN, PLAN.replace("March", "June"))
    now = PLAN.replace("March", "May")
    _edit(env, file, now, env.alex)

    listed, text = call_tool("list_suggested_updates")
    assert [u["conflict"] for u in listed["suggested_updates"]] == [True]
    assert "Fix the date (conflict)" in text
    new, _ = call_tool(
        "suggest_update",
        file_id=str(file.id),
        title="Launch in June",
        patch=_patch(now, PLAN.replace("March", "June")),
        reason="The user chose June.",
        replaces_suggested_update_id=str(old.id),
    )
    # Nothing closes before the person applies it.
    assert env.session.get(SuggestedUpdate, old.id, populate_existing=True).status == "open"
    call_tool("apply_suggested_update", suggested_update_id=new["suggested_update_id"])

    env.session.expire_all()
    assert env.session.get(SuggestedUpdate, old.id).status == "dismissed"
    assert "June" in _text(env, file)
    applied, closed = env.changes()[-2:]
    assert (applied.action, applied.reason) == ("suggestion_applied", None)
    assert (closed.action, closed.proposal_title, closed.reason) == (
        "suggestion_dismissed",
        "Fix the date",
        "Replaced by a newer version: Launch in June",
    )


def test_only_an_open_suggestion_for_the_same_file_can_be_replaced(env) -> None:
    file = _upload(env)
    other = _upload(env, "x\n", name="other.md")
    elsewhere = _suggest(env, other, "x\n", "y\n")
    decided = _suggest(env, file, "one\n", "two\n")
    service = SuggestedUpdateService(env.session)
    service.set_status(
        project_id=env.project,
        suggested_update_id=decided.id,
        status="dismissed",
        actor=env.alex,
    )
    for replaces_id in (elsewhere.id, decided.id, uuid4()):
        with pytest.raises(SuggestedUpdateInvalidError, match="open one for the same file"):
            service.create(
                project_id=env.project,
                target_file_id=file.id,
                title="A",
                patch=_patch("one\n", "three\n"),
                replaces_id=replaces_id,
            )
