"""Nobody gets anything from a Google Drive file that they cannot open in Google Drive (D-099).

Every connected file has a code word in its name, text, summary, notes, history, suggestions and
in saved chat answers. The tests ask every project route, every MCP tool and the chat for it, as
people with different access. A new route or tool fails here until it is added.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from api.routers import avatars, projects
from engine.auth.tokens import issue_jwt
from engine.config import get_settings
from engine.models import (
    AccessGroup,
    AccessGroupMember,
    Card,
    CardConnection,
    Chat,
    ChatMessage,
    Chunk,
    ConnectedSource,
    ConnectedSourceItem,
    DocumentMetadata,
    File,
    FileAccess,
    FileNote,
    OAuthClient,
    Project,
    ProjectChange,
    ProjectMember,
    Store,
    StoreFile,
    SuggestedUpdate,
    User,
)
from engine.providers import usage
from engine.providers.base import ToolCall, TurnToolCall
from engine.readers import Reader, all_files, read_as

UPLOADED = "BADGER"
# Who can open each file in Google Drive, besides Alex, who connected the folder.
SHARING = {
    "MARMOT": [("user", "alex@example.com")],
    "PELICAN": [("user", "sam@example.com")],
    "LANTERN": [("anyone", "")],
    "WALNUT": [("group", "team@example.com")],
    "OTTER": [("domain", "partner.example.com")],
    "HERON": [("user", "sam@example.com"), ("user", "kim@example.com")],  # Checked too long ago.
    "FALCON": [("user", "sam@example.com")],  # Until yesterday.
}
SEES = {
    "alex": set(SHARING),
    "sam": {"PELICAN", "LANTERN"},
    "kim": {"LANTERN"},
    "pat": {"LANTERN", "OTTER"},
}
EMAILS = {
    "alex": "alex@example.com",
    "sam": "Sam@Example.com",
    "kim": "kim@example.com",
    "pat": "pat@partner.example.com",
}
P = "/v1/projects/{project_id}"
SHA = "a" * 64


# --- People ask ---


@pytest.mark.parametrize("person", ["sam", "kim", "pat"])
def test_no_route_gives_away_a_hidden_file(world, person) -> None:
    client = world.client(person)
    routes = _project_routes()
    assert routes == set(world.requests(person, "MARMOT")) | NO_FILE_CONTENT

    seen: set[str] = set()
    for word in SHARING:
        for (method, path), options in world.requests(person, word).items():
            if method != "GET" and word in SEES[person]:
                continue  # A real change to a file they may use.
            for request in options if isinstance(options, list) else [options]:
                url = path.format(**{"project_id": world.project, **request.pop("path", {})})
                response = client.request(method, url, **request)
                answer = f"{response.text} {response.headers}"
                found = _words(answer)
                assert found <= SEES[person], (method, path, word, response.status_code)
                assert response.status_code < 500, (method, path, response.text)
                if "{file_id}" in path and word not in SEES[person]:
                    assert response.status_code in (403, 404, 422), (method, path, response.text)
                seen |= found
    assert seen == SEES[person]
    assert _words(json.dumps(world.prompts)) <= SEES[person]
    assert world.state_of(set(SHARING) - SEES[person]) == world.untouched(person)


def test_the_person_who_connected_the_folder_sees_all_files(world) -> None:
    client = world.client("alex")
    files = client.get(f"/v1/projects/{world.project}/files").text
    assert _words(files) == set(SHARING)
    hits = client.post(
        f"/v1/projects/{world.project}/search", json={"query": "code word", "top_k": 50}
    )
    assert _words(hits.text) == set(SHARING)


def test_only_public_files_are_marked(world) -> None:
    files = world.client("alex").get(f"/v1/projects/{world.project}/files").json()
    assert [f["filename"] for f in files if f["is_public"]] == ["LANTERN-plan.md"]


def test_a_chat_answer_stays_but_its_hidden_sources_are_empty(world) -> None:
    chat = world.client("sam").get(f"/v1/projects/{world.project}/chats/{world.chat['sam']}")
    [_, answer] = chat.json()["messages"]
    assert answer["content"] == "Saved answer [1]."
    shown = {c["filename"] for c in answer["citations"]}
    assert shown == {"PELICAN-plan.md", "LANTERN-plan.md", "Source not available"}
    # `[N]` in the answer counts them, so none is taken out.
    assert len(answer["citations"]) == len(SHARING)


def test_folders_are_shown_only_with_a_visible_file(world) -> None:
    root = world.client("sam").get(
        f"/v1/projects/{world.project}/connected-sources/{world.source}/items"
    )
    names = {item["name"] for item in root.json()["folders"]}
    assert names == {"PELICAN-folder", "LANTERN-folder"}


# --- Agents ask ---


@pytest.mark.parametrize("person", ["sam", "kim", "pat"])
def test_no_tool_gives_away_a_hidden_file(world, person) -> None:
    tools = {tool.name for tool in asyncio.run(world.mcp.list_tools())}
    assert tools == set(world.tool_calls(person, "MARMOT"))

    seen: set[str] = set()
    for word in SHARING:
        for name, calls in world.tool_calls(person, word).items():
            if name in WRITING_TOOLS and word in SEES[person]:
                continue
            for arguments in calls:
                answer = world.call_tool(person, name, arguments)
                found = _words(answer)
                assert found <= SEES[person], (name, arguments, answer)
                seen |= found
    assert seen == SEES[person]
    assert _words(json.dumps(world.prompts)) <= SEES[person]
    assert world.state_of(set(SHARING) - SEES[person]) == world.untouched(person)


def test_chat_searches_only_what_the_person_can_open(world) -> None:
    from api.agents.chat_tools import TOOL_HANDLERS
    from api.agents.edit_tools import EDIT_TOOL_HANDLERS

    for person in ("sam", "kim"):
        for word in SHARING:
            ids = {"file_id": str(world.files[word])}
            calls = {
                "search": {"query": f"{word.lower()[:4]} code word", "top_k": 20},
                "list_folders": {},
                "list_files": {},
                "get_file_chunks": ids,
                "list_suggested_updates": {},
                "read_file": ids,
                "propose_edit": {**ids, "title": "T", "edits": [{"find": "x", "replace": "y"}]},
                "propose_file": {"filename": f"{word}-plan.md", "content": "x"},
                # Tickets have their own tests in `test_ticket_chat.py`. A file is none.
                "search_tickets": {"query": f"{word.lower()[:4]} code word"},
                "read_ticket": {"ticket": str(world.files[word])},
            }
            assert set(calls) == {*TOOL_HANDLERS, *EDIT_TOOL_HANDLERS}
            del calls["propose_file"]  # Repeats the name it was given.
            for batch in _batches([[call] for call in calls.items()], 5):
                world.script[:] = [*batch, [("answer", {})]]
                world.prompts.clear()
                answer = world.client(person).post(
                    f"/v1/projects/{world.project}/chats/{world.new_chat(person)}/messages/stream",
                    json={"content": "What is the code word?"},
                )
                assert "event: assistant" in answer.text, answer.text
                assert _words(answer.text) <= SEES[person]
                assert _words(json.dumps(world.prompts)) <= SEES[person]


# --- The rule itself ---


def test_a_session_without_a_person_reads_only_uploads(world) -> None:
    from engine.db import get_session

    session = next(get_session())
    names = set(session.scalars(select(File.filename)))
    assert _words(" ".join(names)) == set()
    assert any(UPLOADED in name for name in names)
    session.close()


def test_every_way_to_read_a_row_follows_the_rule(world) -> None:
    hidden, shared = world.files["MARMOT"], world.files["PELICAN"]
    with Session(world.engine) as session:
        read_as(session, Reader(world.people["sam"], world.project))
        assert session.get(File, hidden) is None
        assert session.get(File, shared) is not None
        assert session.get(File, hidden, with_for_update=True) is None
        [attachment] = session.scalars(select(StoreFile).where(StoreFile.file_id == shared))
        assert attachment.chunks
        with all_files(session):
            assert session.get(File, hidden) is not None
        session.expunge_all()
        assert session.get(File, hidden) is None


def test_access_ends_when_the_sharing_list_changes(world) -> None:
    with Session(world.engine) as session:
        read_as(session, Reader(world.people["sam"], world.project))
        shared = world.files["PELICAN"]
        assert session.scalar(select(File.id).where(File.id == shared))
        for change in (
            update(FileAccess).where(FileAccess.file_id == shared).values(kind="group"),
            update(File)
            .where(File.id == shared)
            .values(access_checked_at=datetime.now(timezone.utc) - timedelta(days=8)),
        ):
            session.execute(change, execution_options={"synchronize_session": False})
            assert session.scalar(select(File.id).where(File.id == shared)) is None
            session.rollback()


def test_a_paused_folder_is_hidden_from_the_person_who_connected_it(world) -> None:
    with Session(world.engine) as session:
        read_as(session, Reader(world.people["alex"], world.project))
        pause = update(ConnectedSource).values(status="paused")
        session.execute(pause, execution_options={"synchronize_session": False})
        names = " ".join(session.scalars(select(File.filename)))
        # Alex is still on the list of one file, and one is public.
        assert _words(names) == {"MARMOT", "LANTERN"}
        session.rollback()


def test_someone_who_took_the_folder_over_sees_what_their_account_found(world) -> None:
    now = datetime.now(timezone.utc)
    with Session(world.engine) as session:
        read_as(session, Reader(world.people["kim"], world.project))
        for change in (
            update(ConnectedSource).values(owner_user_id=world.people["kim"], taken_over_at=now),
            update(ConnectedSourceItem)
            .where(ConnectedSourceItem.file_id == world.files["WALNUT"])
            .values(last_seen_at=now + timedelta(minutes=1)),
        ):
            session.execute(change, execution_options={"synchronize_session": False})
        names = " ".join(session.scalars(select(File.filename)))
        assert _words(names) == {"LANTERN", "WALNUT"}
        session.rollback()


def test_a_domain_must_match_completely(world) -> None:
    with Session(world.engine) as session:
        read_as(session, Reader(world.people["pat"], world.project))
        otter = select(File.id).where(File.id == world.files["OTTER"])
        assert session.scalar(otter)
        for email in ("pat@notpartner.example.com", "pat@sub.partner.example.com", "p@example.com"):
            session.execute(
                update(User).where(User.id == world.people["pat"]).values(email=email),
                execution_options={"synchronize_session": False},
            )
            assert session.scalar(otter) is None, email
        session.rollback()


def test_a_group_opens_a_file_for_the_people_in_it(world) -> None:
    now = datetime.now(timezone.utc)
    walnut = select(File.id).where(File.id == world.files["WALNUT"])
    old = now - timedelta(days=8)
    for kind, value, checked_at, people in (
        ("user", "sam@example.com", now, {"alex", "sam"}),
        ("domain", "partner.example.com", now, {"alex", "pat"}),
        ("user", "sam@example.com", old, {"alex"}),
    ):
        with Session(world.engine) as session:
            session.add(AccessGroup(email="team@example.com", readable=True, checked_at=checked_at))
            session.flush()
            session.add(AccessGroupMember(group_email="team@example.com", kind=kind, value=value))
            session.flush()
            found = set()
            for person, user_id in world.people.items():
                read_as(session, Reader(user_id, world.project))
                if session.scalar(walnut):
                    found.add(person)
            assert found == people, (kind, checked_at)
            session.rollback()


# --- Disconnecting ---


def test_disconnecting_deletes_everything_saved_from_the_folder(build_world) -> None:
    world = build_world()
    url = f"/v1/projects/{world.project}/connected-sources/{world.source}"
    assert world.client("kim").delete(url).status_code == 403
    response = world.client("alex").delete(url)
    assert response.status_code == 204, response.text

    with Session(world.engine) as session:
        in_project = {
            model: session.scalars(select(model).where(model.project_id == world.project)).all()
            for model in (File, StoreFile, Chunk, FileNote, SuggestedUpdate, ConnectedSourceItem)
        }
        messages = session.scalars(
            select(ChatMessage).where(ChatMessage.chat_id.in_(world.chat.values()))
        ).all()
        changes = session.scalars(
            select(ProjectChange).where(ProjectChange.project_id == world.project)
        ).all()
        assert [f.filename for f in in_project[File]] == [f"{UPLOADED}-notes.md"]
        assert len(in_project[StoreFile]) == 1
        assert not in_project[FileNote] and not in_project[SuggestedUpdate]
        assert not in_project[ConnectedSourceItem]
        saved = json.dumps([[m.citations, m.tool_events] for m in messages])
        assert not _words(saved)
        assert {m.content for m in messages if m.role == "assistant"} == {"Saved answer [1]."}
        assert not _words(" ".join(f"{c.filename} {c.reason} {c.proposal_title}" for c in changes))
    [(name, payload)] = world.jobs
    assert name == "delete_source_files_job"
    assert {f"{w}/file" for w in SHARING} <= set(payload["keys"])
    assert f"{UPLOADED}/file" not in payload["keys"]


# --- Speed ---


def test_search_stays_fast_with_many_files(build_world) -> None:
    world = build_world(extra_files=1500, chunks_per_file=8)
    client = world.client("sam")
    url = f"/v1/projects/{world.project}"
    # Right after a large sync PostgreSQL has not counted the new rows. A search then took
    # 15 seconds with an earlier form of the rule.
    timings = {}
    for name, call in {
        "search": lambda: client.post(f"{url}/search", json={"query": "budget", "top_k": 10}),
        "grep": lambda: world.call_tool("sam", "grep", {"pattern": "budget 77 "}),
        "files": lambda: client.get(f"{url}/files"),
    }.items():
        call()
        start = datetime.now()
        result = call()
        timings[name] = (datetime.now() - start).total_seconds()
        assert result
    assert max(timings.values()) < 2, timings


# --- helpers ---


def _words(text: str) -> set[str]:
    return {word for word in SHARING if word.lower() in text.lower()}


def _batches(items, size):
    items = list(items)
    return [items[i : i + size] for i in range(0, len(items), size)]


# These return nothing that comes from a file.
NO_FILE_CONTENT = {
    ("GET", P),
    ("PATCH", P),
    ("DELETE", P),
    ("POST", P + "/avatar"),
    ("DELETE", P + "/avatar"),
    ("GET", P + "/avatar/{version}"),
    ("POST", P + "/members"),
    ("GET", P + "/members"),
    ("POST", P + "/members/{member_user_id}/resend-invite"),
    ("DELETE", P + "/members/{member_user_id}"),
    # Read Google Drive with the person's own Google sign-in.
    ("GET", P + "/connected-sources/google-drive/status"),
    ("GET", P + "/connected-sources/google-drive/connect"),
    ("GET", P + "/connected-sources/google-drive/folders"),
    ("POST", P + "/connected-sources/google-drive/sources"),
    ("DELETE", P + "/connected-sources/google-drive/grant"),
    ("POST", P + "/connected-sources/{source_id}/reconnect"),
    # Deletes the folder for the project. Has its own test.
    ("DELETE", P + "/connected-sources/{source_id}"),
    # Tickets of Jira, which `test_jira_sources.py` checks.
    ("GET", P + "/jira"),
    ("GET", P + "/jira/projects"),
    ("POST", P + "/jira/sources"),
    ("POST", P + "/jira/sources/{source_id}/sync"),
    ("GET", P + "/jira/sources/{source_id}/tickets"),
    ("DELETE", P + "/jira/sources/{source_id}"),
    ("GET", P + "/jira/ticket-links"),
    ("GET", P + "/jira/tickets/{ticket_id}"),
    ("GET", P + "/jira/tickets/{ticket_id}/text"),
    # Chat management without messages.
    ("DELETE", P + "/chats/{chat_id}"),
    ("PATCH", P + "/chats/{chat_id}"),
    ("POST", P + "/chats/{chat_id}/requests/{request_id}/stop"),
    # Have their own test, because they run the agent.
    ("POST", P + "/chats/{chat_id}/messages"),
    ("POST", P + "/chats/{chat_id}/messages/stream"),
}
WRITING_TOOLS = {
    "suggest_update",
    "apply_suggested_update",
    "dismiss_suggested_update",
    "apply_text_patch",
}


def _project_routes() -> set[tuple[str, str]]:
    routers = [getattr(projects, name) for name in projects.__all__] + [avatars.router]
    return {
        (method, route.path)
        for router in routers
        for route in router.routes
        if "{project_id}" in route.path
        for method in route.methods - {"HEAD"}
    }


class World:
    def __init__(self, engine, app, mcp, monkeypatch, extra_files, chunks_per_file) -> None:
        self.engine, self.app, self.mcp = engine, app, mcp
        self._monkeypatch = monkeypatch
        self.people: dict[str, UUID] = {}
        self.files: dict[str, UUID] = {}
        self.notes: dict[str, UUID] = {}
        self.suggestions: dict[str, UUID] = {}
        self.changes: dict[str, int] = {}
        self.items: dict[str, UUID] = {}
        self.folders: dict[str, UUID] = {}
        self.chunks: dict[str, UUID] = {}
        self.chat: dict[str, UUID] = {}
        self.answers: dict[str, UUID] = {}
        self.prompts: list[str] = []
        self.jobs: list[tuple[str, dict]] = []
        self.script: list[list] = []
        with Session(engine) as session:
            self._fill(session, extra_files, chunks_per_file)
            session.commit()
        self._before = self.state_of(set(SHARING))

    def _fill(self, session: Session, extra_files: int, chunks_per_file: int) -> None:
        suffix = uuid4().hex[:8]
        for name, email in EMAILS.items():
            known = session.scalar(select(User.id).where(User.email == email))
            if known is None:
                user = User(id=uuid4(), email=email, name=name.title())
                session.add(user)
                known = user.id
            self.people[name] = known
        session.flush()
        self.project = uuid4()
        session.add(
            Project(
                id=self.project, name="P", slug=f"p-{suffix}", created_by_user_id=self.people["sam"]
            )
        )
        session.flush()
        # Sam owns the project, which gives no more access to files.
        for name, user_id in self.people.items():
            role = "owner" if name == "sam" else "member"
            session.add(ProjectMember(project_id=self.project, user_id=user_id, role=role))
        self.store = uuid4()
        session.add(
            Store(
                id=self.store,
                project_id=self.project,
                name="Default",
                embedding_dim=768,
                is_default=True,
            )
        )
        if session.get(OAuthClient, "client-1") is None:
            session.add(OAuthClient(client_id="client-1", client_metadata={"client_name": "A"}))
        self.source = uuid4()
        session.add(
            ConnectedSource(
                id=self.source,
                project_id=self.project,
                owner_user_id=self.people["alex"],
                provider="google_drive",
                display_name="Plans",
                status="error",
                last_error="Could not read MARMOT-plan.md",
                root_external_id="root",
                root_name="Plans",
            )
        )
        session.flush()
        for number, word in enumerate([UPLOADED, *SHARING], start=1):
            self._add_file(session, word, number)
        session.flush()
        self._connect_everything(session)
        self._add_many(session, extra_files, chunks_per_file)
        session.flush()
        for name in EMAILS:
            self._add_chat(session, name)

    def _connect_everything(self, session: Session) -> None:
        """Every file names its code word in a section, which replaces that of each other file."""
        cards = {
            word: Card(
                id=uuid4(),
                project_id=self.project,
                source="file",
                external_id=f"{file_id}#1",
                kind="section",
                file_id=file_id,
                title=f"{word} section",
                summary=f"The code word of the budget is {word}.",
                chunk_ids=[str(self.chunks[word])],
                format_version=1,
            )
            for word, file_id in self.files.items()
        }
        session.add_all(cards.values())
        session.flush()
        session.add_all(
            CardConnection(
                from_card_id=new.id, to_card_id=old.id, kind="replaces", found_by="model"
            )
            for new in cards.values()
            for old in cards.values()
            if new is not old
        )

    def _add_file(self, session: Session, word: str, number: int) -> None:
        now = datetime.now(timezone.utc)
        connected = word != UPLOADED
        file = File(
            id=uuid4(),
            project_id=self.project,
            folder_path=f"/Plans/{word}-folder" if connected else "/",
            filename=f"{word}-plan.md" if connected else f"{word}-notes.md",
            mime_type="text/markdown",
            byte_size=10,
            sha256=f"{number:064x}",
            storage_key=f"{word}/file",
            source_type="connector" if connected else "direct_upload",
            source_provider="google_drive" if connected else None,
            external_id=f"{word}-id" if connected else None,
            access_checked_at=now - timedelta(days=8 if word == "HERON" else 1),
        )
        session.add(file)
        session.flush()
        self.files[word] = file.id
        attachment = StoreFile(
            id=uuid4(),
            project_id=self.project,
            store_id=self.store,
            file_id=file.id,
            status="completed",
            summary=f"About {word}",
            label=f"{word}-label"[:60],
        )
        session.add(attachment)
        session.flush()
        chunk = Chunk(
            id=uuid4(),
            project_id=self.project,
            store_id=self.store,
            store_file_id=attachment.id,
            ordinal=0,
            content=f"The code word of the budget is {word}.",
            embedding=[0.1] * 768,
        )
        session.add(chunk)
        self.chunks[word] = chunk.id
        session.add(
            DocumentMetadata(
                file_id=file.id,
                project_id=self.project,
                document_kind="plan",
                topics=[f"{word} topic"],
                metadata_text=f"{word} code word budget",
            )
        )
        if not connected:
            return
        for kind, value in SHARING[word]:
            expired = now - timedelta(days=1) if word == "FALCON" else None
            session.add(FileAccess(file_id=file.id, kind=kind, value=value, expires_at=expired))
        folder = ConnectedSourceItem(
            id=uuid4(),
            connected_source_id=self.source,
            project_id=self.project,
            item_type="folder",
            external_id=f"{word}-folder-id",
            parent_external_id="root",
            name=f"{word}-folder",
            display_path=f"/Plans/{word}-folder",
            sync_status="synced",
        )
        item = ConnectedSourceItem(
            id=uuid4(),
            connected_source_id=self.source,
            project_id=self.project,
            file_id=file.id,
            item_type="file",
            external_id=f"{word}-id",
            parent_external_id=f"{word}-folder-id",
            name=file.filename,
            display_path=f"/Plans/{word}-folder/{file.filename}",
            sync_status="synced",
            last_seen_at=now - timedelta(hours=1),
        )
        note = FileNote(
            id=uuid4(),
            project_id=self.project,
            file_id=file.id,
            file_sha256=file.sha256,
            title=f"{word} note",
            old_text=word,
            new_text=f"{word} new",
        )
        suggestion = SuggestedUpdate(
            id=uuid4(),
            project_id=self.project,
            target_file_id=file.id,
            target_file_sha256=file.sha256,
            status="open",
            title=f"{word} suggestion",
            problem=word,
            patch=f"--- a\n+++ b\n@@ -1 +1 @@\n-{word}\n+{word} new\n",
            rationale=word,
        )
        session.add_all([folder, item, note, suggestion])
        self.folders[word], self.items[word] = folder.id, item.id
        self.notes[word], self.suggestions[word] = note.id, suggestion.id
        self.changes[word] = number
        session.add(
            ProjectChange(
                project_id=self.project,
                number=number,
                file_id=file.id,
                filename=file.filename,
                action="created",
                via="sync",
                reason=word,
                after_sha256=file.sha256,
                version_key=f"{word}/version",
            )
        )

    def _add_many(self, session: Session, files: int, chunks_per_file: int) -> None:
        rows = [
            {
                "id": uuid4(),
                "project_id": self.project,
                "folder_path": "/Plans",
                "filename": f"extra-{n}.md",
                "mime_type": "text/markdown",
                "byte_size": 1,
                "sha256": f"{n + 1000:064x}",
                "storage_key": f"extra/{n}",
                "source_type": "connector",
                "source_provider": "google_drive",
                "external_id": f"extra-{n}",
                "access_checked_at": datetime.now(timezone.utc),
            }
            for n in range(files)
        ]
        if not rows:
            return
        session.execute(File.__table__.insert(), rows)
        session.execute(
            FileAccess.__table__.insert(),
            [
                {
                    "file_id": row["id"],
                    "kind": "user",
                    "value": "sam@example.com" if n % 3 == 0 else f"other{k}@example.com",
                }
                for n, row in enumerate(rows)
                for k in range(1 if n % 3 == 0 else 5)
            ],
        )
        attachments = [
            {
                "id": uuid4(),
                "project_id": self.project,
                "store_id": self.store,
                "file_id": row["id"],
                "status": "completed",
                "attributes": {},
                "chunking_strategy": {},
            }
            for row in rows
        ]
        session.execute(StoreFile.__table__.insert(), attachments)
        columns = [c for c in Chunk.__table__.c if c.name != "content_tsv"]
        assert columns
        chunks = [
            {
                "id": uuid4(),
                "project_id": self.project,
                "store_id": self.store,
                "store_file_id": row["id"],
                "ordinal": k,
                "content": f"The budget {n} part {k} of the plan.",
                "embedding": [((n * 7 + k * 3 + i) % 11) / 11 for i in range(768)],
            }
            for n, row in enumerate(attachments)
            for k in range(chunks_per_file)
        ]
        for batch in _batches(chunks, 1000):
            session.execute(Chunk.__table__.insert(), batch)

    def _add_chat(self, session: Session, person: str) -> None:
        chat = Chat(id=uuid4(), project_id=self.project, user_id=self.people[person], title="Chat")
        session.add(chat)
        session.flush()
        now = datetime.now(timezone.utc)
        citations = [
            {
                "chunk_id": str(self.chunks[word]),
                "store_file_id": str(uuid4()),
                "store_id": str(self.store),
                "file_id": str(self.files[word]),
                "filename": f"{word}-plan.md",
                "folder_path": f"/Plans/{word}-folder",
                "page_no": None,
                "score": 0.5,
                "content": f"The code word is {word}.",
            }
            for word in SHARING
        ]
        events = [
            {
                "id": f"event-{number}",
                "name": "read_file",
                "arguments": {"file_id": str(self.files[word])},
                "summary": f"read {word}-plan.md",
                "result": {
                    "total": 1,
                    "items": [
                        {
                            "kind": "file",
                            "title": f"{word}-plan.md",
                            "file_id": str(self.files[word]),
                            "excerpt": word,
                        }
                    ],
                    "suggestions": [
                        {
                            "suggested_update_id": str(self.suggestions[word]),
                            "file_id": str(self.files[word]),
                            "filename": f"{word}-plan.md",
                            "title": word,
                            "lines_added": 1,
                            "lines_removed": 1,
                        }
                    ],
                },
            }
            for number, word in enumerate(SHARING)
        ]
        answer = ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            role="assistant",
            content="Saved answer [1].",
            citations=citations,
            tool_events=events,
            created_at=now,
        )
        session.add(
            ChatMessage(
                id=uuid4(),
                chat_id=chat.id,
                role="user",
                content="Question",
                created_at=now - timedelta(seconds=1),
            )
        )
        session.add(answer)
        self.chat[person], self.answers[person] = chat.id, answer.id

    def new_chat(self, person: str) -> UUID:
        """A follow-up question, so the saved sources are offered to the model again."""
        with Session(self.engine) as session:
            self._add_chat(session, person)
            session.commit()
        return self.chat[person]

    def client(self, person: str) -> TestClient:
        client = TestClient(self.app, raise_server_exceptions=False)
        client.cookies.set(get_settings().jwt_cookie_name, issue_jwt(self.people[person]))
        return client

    def call_tool(self, person: str, name: str, arguments: dict) -> str:
        from api import mcp_server

        token = SimpleNamespace(
            user_id=self.people[person],
            project_id=self.project,
            client_id="client-1",
            scopes=["search:read", "files:read", "files:write"],
        )
        self._monkeypatch.setattr(mcp_server, "get_access_token", lambda: token)
        try:
            result = asyncio.run(self.mcp.call_tool(name, arguments))
        except Exception as error:  # noqa: BLE001 -- what the agent is told counts too
            assert type(error).__name__ == "ToolError", (name, arguments, repr(error.__cause__))
            return str(error)
        return result.model_dump_json()

    def state_of(self, words: set[str]) -> dict:
        with Session(self.engine) as session:
            files = {w: session.get(File, self.files[w]) for w in sorted(words)}
            return {
                w: (
                    f.filename,
                    f.sha256,
                    f.archived_at,
                    f.folder_id,
                    session.get(FileNote, self.notes[w]) is not None,
                    session.get(SuggestedUpdate, self.suggestions[w]).status,
                    session.get(ConnectedSourceItem, self.items[w]).sync_status,
                    session.get(ConnectedSourceItem, self.folders[w]).sync_status,
                )
                for w, f in files.items()
            }

    def untouched(self, person: str) -> dict:
        return {w: v for w, v in self._before.items() if w not in SEES[person]}

    def requests(self, person: str, word: str) -> dict:
        file = {"path": {"file_id": self.files[word]}}
        note = {"path": {"file_id": self.files[word], "note_id": self.notes[word]}}
        suggestion = {"path": {"suggested_update_id": self.suggestions[word]}}
        change = {"path": {"number": self.changes[word]}}
        item = {"path": {"source_id": self.source, "item_id": self.items[word]}}
        folder = {"path": {"source_id": self.source, "item_id": self.folders[word]}}
        chat = {"path": {"chat_id": self.chat[person]}}
        message = {"path": {"chat_id": self.chat[person], "message_id": self.answers[person]}}
        query = f"{word.lower()[:4]} code word"
        patch = self._patch(word)
        upload = {"files": {"file": ("a.pdf", b"x", "application/pdf")}}
        folders = P + "/folders"
        return {
            ("GET", P + "/brief"): {},
            ("GET", P + "/files"): [{}, {"params": {"include_archived": True}}],
            ("POST", P + "/files"): {"files": {"file": (f"{uuid4().hex}.md", b"x", "text/plain")}},
            ("GET", P + "/files/{file_id}"): dict(file),
            ("PATCH", P + "/files/{file_id}"): {**file, "json": {"attributes": {"a": 1}}},
            ("POST", P + "/files/{file_id}/retry"): dict(file),
            ("PATCH", P + "/files/{file_id}/metadata"): {**file, "json": {"filename": "x.md"}},
            ("POST", P + "/files/{file_id}/archive"): dict(file),
            ("POST", P + "/files/{file_id}/restore"): dict(file),
            ("GET", P + "/files/{file_id}/text"): dict(file),
            ("GET", P + "/files/{file_id}/extracted-text"): dict(file),
            ("PUT", P + "/files/{file_id}/text"): {
                **file,
                "json": {"content": "x", "expected_sha256": SHA},
            },
            ("PUT", P + "/files/{file_id}/content"): {**file, **upload},
            ("GET", P + "/files/{file_id}/download"): dict(file),
            ("DELETE", P + "/files/{file_id}"): dict(file),
            ("GET", P + "/files/{file_id}/chunks"): dict(file),
            ("GET", P + "/files/{file_id}/notes"): dict(file),
            ("DELETE", P + "/files/{file_id}/notes/{note_id}"): note,
            ("GET", folders): {},
            ("POST", folders): {"json": {"name": uuid4().hex}},
            ("PATCH", folders + "/{folder_id}"): {
                "path": {"folder_id": self.folders[word]},
                "json": {"name": "x"},
            },
            ("POST", folders + "/{folder_id}/archive"): {"path": {"folder_id": self.folders[word]}},
            ("POST", folders + "/{folder_id}/restore"): {"path": {"folder_id": self.folders[word]}},
            ("DELETE", folders + "/{folder_id}"): {"path": {"folder_id": self.folders[word]}},
            ("POST", P + "/search"): {"json": {"query": query, "top_k": 50}},
            ("POST", P + "/query"): {
                "json": {"query": query, "hits": [self._hit(word)], "include_prompt": False}
            },
            ("GET", P + "/chats"): {},
            ("POST", P + "/chats"): {"json": {}},
            ("GET", P + "/chats/{chat_id}"): chat,
            ("POST", P + "/chats/{chat_id}/messages/{message_id}/citation-checks"): message,
            ("POST", P + "/chats/{chat_id}/messages/{message_id}/drafts/{event_id}"): {
                "path": {**message["path"], "event_id": "event-0"},
                "json": {"filename": "x.md"},
            },
            ("GET", P + "/connected-sources"): {},
            ("GET", P + "/connected-sources/{source_id}/items"): [
                {"path": {"source_id": self.source}},
                {
                    "path": {"source_id": self.source},
                    "params": {"parent_item_id": str(self.folders[word])},
                },
            ],
            ("POST", P + "/connected-sources/{source_id}/sync"): {
                "path": {"source_id": self.source}
            },
            ("POST", P + "/connected-sources/{source_id}/items/{item_id}/ignore"): [
                dict(item),
                dict(folder),
            ],
            ("POST", P + "/connected-sources/{source_id}/items/{item_id}/restore"): [
                dict(item),
                dict(folder),
            ],
            ("GET", P + "/suggested-updates"): {},
            ("POST", P + "/suggested-updates"): {
                "json": {
                    "target_file_id": str(self.files[word]),
                    "title": "T",
                    "patch": patch,
                    "reason": "R",
                }
            },
            ("GET", P + "/suggested-updates/{suggested_update_id}"): dict(suggestion),
            ("GET", P + "/suggested-updates/{suggested_update_id}/preview"): dict(suggestion),
            ("PATCH", P + "/suggested-updates/{suggested_update_id}"): {
                **suggestion,
                "json": {"status": "dismissed"},
            },
            ("POST", P + "/suggested-updates/{suggested_update_id}/apply"): dict(suggestion),
            ("GET", P + "/changes"): [{}, {"params": {"file_id": str(self.files[word])}}],
            ("GET", P + "/changes/{number}/content"): dict(change),
            ("POST", P + "/changes/{number}/restore"): dict(change),
        }

    def tool_calls(self, person: str, word: str) -> dict[str, list[dict]]:
        file = {"file_id": str(self.files[word])}
        suggestion = {"suggested_update_id": str(self.suggestions[word])}
        # An answer can repeat what the agent sent, so nothing here contains the code word.
        half = word.lower()[:4]
        return {
            "search": [{"query": "code word budget", "top_k": 50}],
            "grep": [
                {"pattern": half},
                {"pattern": "code word", "list_matches": True},
                {"pattern": "[A-Z]{5,}", "list_matches": True, "case_sensitive": True},
                {"pattern": "code", **file},
                {"pattern": "code", "filename": half},
            ],
            "query": [{"question": "code word budget", "top_k": 20}],
            "context": [{**file, "chunk_id": str(self.chunks[word])}],
            "read_file": [file],
            "snapshot": [{}],
            "list_tree": [
                {},
                {"source_id": str(self.source)},
                {"source_id": str(self.source), "parent_item_id": str(self.folders[word])},
            ],
            "read_document_card": [file],
            "connections": [
                {**file, "steps": 2},
                {**file, "chunk_id": str(self.chunks[word]), "steps": 2},
            ],
            "search_tickets": [{"query": "code word budget"}, {"query": half}],
            # Tickets have their own test. A file is none.
            "read_ticket": [{"ticket": half}, {"ticket": file["file_id"]}],
            "search_documents": [{"query": "code word budget"}, {"query": half}],
            "suggest_update": [
                {
                    **file,
                    "title": "T",
                    "patch": "--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n",
                    "reason": "R",
                }
            ],
            "run_knowledge_review": [
                {"change_summary": "budget"},
                {"change_summary": "budget", "target_file_ids": [file["file_id"]]},
            ],
            "list_suggested_updates": [{}, {"status": None}],
            "apply_suggested_update": [suggestion],
            "dismiss_suggested_update": [suggestion],
            "read_text_file": [file],
            "apply_text_patch": [{**file, "expected_sha256": SHA, "patch": "x"}],
            "create_text_file": [{"filename": f"{uuid4().hex}.md", "content": "x"}],
            "list_changes": [{}, {"since_number": 0}, file],
            "read_change": [{"number": self.changes[word]}],
        }

    def _patch(self, word: str) -> str:
        return "--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n"

    def _hit(self, word: str) -> dict:
        return {
            "chunk_id": str(self.chunks[word]),
            "store_file_id": str(uuid4()),
            "store_id": str(self.store),
            "file_id": str(self.files[word]),
            "content": "given by the caller",
            "page_no": None,
            "score": 0.5,
            "vector_rank": None,
            "lexical_rank": None,
        }


class FakeStorage:
    def get(self, key: str) -> bytes:
        return f"The code word is {key.split('/')[0]}.\n".encode()

    def put(self, *args, **kwargs) -> None:
        pass

    def delete(self, key: str) -> None:
        pass


@pytest.fixture
def build_world(database_url, monkeypatch) -> Iterator:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-enough-characters-for-hs256")
    monkeypatch.setenv("DECISION_MODEL", "off")
    get_settings.cache_clear()
    # These read the settings when they are imported.
    import api.main as main
    from api import mcp_server
    from api.agents.graph import orchestrator, synthesizer
    from api.services import (
        file_note_service,
        file_service,
        file_text_service,
        project_brief_service,
        project_change_service,
        search_service,
    )
    from engine.db import get_engine, get_sessionmaker
    from engine.providers import decisions
    from engine.services import connected_source_service

    for cached in (get_engine, get_sessionmaker, decisions.get_decision_provider):
        cached.cache_clear()
    monkeypatch.setattr(usage, "persist_usage", lambda values: None)

    server = {}
    build = MCPServer.streamable_http_app

    def capture(self, *args, **kwargs):
        server["mcp"] = self
        return build(self, *args, **kwargs)

    monkeypatch.setattr(MCPServer, "streamable_http_app", capture)
    app = main.create_app()
    current: dict[str, World] = {}

    class Llm:
        def generate(self, system: str, user: str) -> str:
            current["world"].prompts.append(user)
            return "An answer."

        def stream(self, system: str, user: str):
            current["world"].prompts.append(user)
            yield "An answer [1]."

        def generate_with_tools_stream(self, system, messages, tools, **kwargs):
            world = current["world"]
            world.prompts += [str(m.content) for m in messages]
            for name, arguments in world.script.pop(0):
                yield TurnToolCall(call=ToolCall(id=uuid4().hex, name=name, arguments=arguments))

    embedding = SimpleNamespace(embed=lambda texts: [[0.1] * 768 for _ in texts])
    queue = SimpleNamespace(
        enqueue=lambda *job: current["world"].jobs.append(job),
        enqueue_with=lambda session, *job: current["world"].jobs.append(job),
    )
    for module in (search_service, orchestrator, synthesizer, project_brief_service):
        monkeypatch.setattr(module, "get_llm_provider", Llm)
    monkeypatch.setattr(search_service, "get_embedding_provider", lambda vectors: embedding)
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: True)
    for module in (file_service, file_note_service, connected_source_service):
        monkeypatch.setattr(module, "get_queue", lambda: queue)
    for module in (
        file_service,
        file_text_service,
        project_change_service,
        connected_source_service,
    ):
        monkeypatch.setattr(module, "get_file_storage", FakeStorage)

    def make(extra_files: int = 0, chunks_per_file: int = 1) -> World:
        world = World(get_engine(), app, server["mcp"], monkeypatch, extra_files, chunks_per_file)
        current["world"] = world
        return world

    assert mcp_server
    yield make
    get_engine().dispose()
    for cached in (get_engine, get_sessionmaker, get_settings):
        cached.cache_clear()


@pytest.fixture
def world(build_world) -> World:
    return build_world()
