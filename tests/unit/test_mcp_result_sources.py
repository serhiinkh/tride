"""MCP passages name the document they come from, so an agent needs no extra call."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import UUID, uuid4

import anyio
import pytest

from api import mcp_server
from api.services import FileOrigin, FileService

PROJECT_ID = uuid4()
UPLOAD = FileOrigin("notes.md", "/Meetings/", "direct_upload", None)
DRIVE = FileOrigin("Plan.docx", "/Team Drive/", "connector", "google_drive")


def _hit(file_id: UUID) -> SimpleNamespace:
    return SimpleNamespace(
        chunk_id=uuid4(),
        file_id=file_id,
        store_file_id=uuid4(),
        store_id=uuid4(),
        content="The launch moved to May.",
        page_no=None,
        score=0.03,
        vector_rank=1,
        lexical_rank=None,
    )


@pytest.fixture
def call(monkeypatch):
    """Run one tool as the server would, with fake search and file services."""
    origins: dict[UUID, FileOrigin] = {}
    hits: list[SimpleNamespace] = []
    lookups: list[list[UUID]] = []

    class Search:
        def __init__(self, session):
            pass

        def search(self, **kwargs):
            return hits

        def summarize(self, **kwargs):
            return SimpleNamespace(answer="In May.")

    class Files:
        def __init__(self, session):
            pass

        def list_file_origins(self, project_id, file_ids):
            assert project_id == PROJECT_ID
            lookups.append(file_ids)
            return {i: origins[i] for i in file_ids if i in origins}

        def get_chunk_context(self, **kwargs):
            return [
                SimpleNamespace(
                    id=kwargs["chunk_id"], ordinal=n, **{k: v for k, v in vars(h).items()}
                )
                for n, h in enumerate(hits)
            ]

    tools = {}

    class Server:
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, name, **kwargs):
            return lambda fn: tools.setdefault(name, fn)

        def streamable_http_app(self, **kwargs):
            return SimpleNamespace(router=SimpleNamespace(routes=[]))

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(mcp_server, "MCPServer", Server)
    monkeypatch.setattr(mcp_server, "SearchService", Search)
    monkeypatch.setattr(mcp_server, "FileService", Files)
    monkeypatch.setattr(mcp_server, "get_sessionmaker", lambda: lambda: nullcontext(None))
    monkeypatch.setattr(mcp_server, "_current_project_id", lambda: PROJECT_ID)
    mcp_server.create_mcp_app()

    def run(name: str, **kwargs):
        async def invoke():
            return await tools[name](**kwargs)

        result = anyio.run(invoke)
        return result.structured_content, result.content[0].text

    return SimpleNamespace(run=run, origins=origins, hits=hits, lookups=lookups)


@pytest.mark.parametrize(
    ("tool", "args"), [("search", {"query": "launch"}), ("query", {"question": "launch?"})]
)
def test_hits_name_their_file_folder_and_source(call, tool, args):
    upload, drive = uuid4(), uuid4()
    call.origins.update({upload: UPLOAD, drive: DRIVE})
    call.hits.extend([_hit(upload), _hit(drive), _hit(upload)])

    data, _ = call.run(tool, **args)

    assert [h["filename"] for h in data["hits"]] == ["notes.md", "Plan.docx", "notes.md"]
    assert [h["rank"] for h in data["hits"]] == [1, 2, 3]
    assert data["hits"][1]["folder_path"] == "/Team Drive/"
    assert [h["source"] for h in data["hits"]] == ["direct_upload", "google_drive", "direct_upload"]
    assert len(call.lookups) == 1


def test_search_text_names_the_file_for_clients_that_read_only_text(call):
    upload, drive = uuid4(), uuid4()
    call.origins.update({upload: UPLOAD, drive: DRIVE})
    call.hits.extend([_hit(upload), _hit(drive)])

    _, text = call.run("search", query="launch")

    assert "[1] /Meetings/notes.md (direct_upload) chunk=" in text
    assert "[2] /Team Drive/Plan.docx (google_drive) chunk=" in text


def test_results_carry_only_what_an_agent_can_use(call):
    file_id = uuid4()
    call.origins[file_id] = UPLOAD
    call.hits.append(_hit(file_id))
    place = {"filename", "folder_path", "source"}

    data, _ = call.run("search", query="launch")
    assert set(data["hits"][0]) == {"rank", "chunk_id", "file_id", "content"} | place

    data, _ = call.run("context", file_id=str(file_id), chunk_id=str(uuid4()))
    assert set(data["chunks"][0]) == {"chunk_id", "ordinal", "content"}
    assert data["file_id"] == str(file_id) and place <= set(data)

    call.hits[0].page_no = 3
    data, text = call.run("search", query="launch")
    assert data["hits"][0]["page_no"] == 3 and "page=3" in text


def test_a_file_deleted_meanwhile_does_not_break_search(call):
    call.hits.append(_hit(uuid4()))

    data, text = call.run("search", query="launch")

    assert data["hits"][0]["filename"] is None
    assert "[1] chunk=" in text


def test_context_names_its_file(call):
    file_id = uuid4()
    call.origins[file_id] = UPLOAD
    call.hits.append(_hit(file_id))

    data, text = call.run("context", file_id=str(file_id), chunk_id=str(uuid4()))

    assert (data["filename"], data["folder_path"]) == ("notes.md", "/Meetings/")
    assert text.startswith("Loaded 1 neighboring chunks from /Meetings/notes.md (direct_upload)")


def test_origins_never_include_files_of_another_project():
    def row(project_id, **kwargs):
        return SimpleNamespace(
            id=uuid4(), project_id=project_id, filename="a.md", folder_id=None, **kwargs
        )

    mine = row(PROJECT_ID, folder_path="/", source_type="direct_upload", source_provider=None)
    drive = row(
        PROJECT_ID, folder_path="/Drive/", source_type="connector", source_provider="google_drive"
    )
    other = row(uuid4(), folder_path="/", source_type="direct_upload", source_provider=None)
    service = FileService.__new__(FileService)
    service._files = SimpleNamespace(find_many_by_ids=lambda ids: [mine, drive, other])

    origins = service.list_file_origins(PROJECT_ID, [mine.id, drive.id, other.id])

    assert set(origins) == {mine.id, drive.id}
    assert origins[drive.id].folder_path == "/Drive/"


def test_grep_names_each_file_once_and_says_when_lines_are_left_out(call, monkeypatch):
    file_id, chunk_id = uuid4(), uuid4()
    piece = SimpleNamespace(chunk_id=chunk_id, page_no=None, lines=["CHAT_ENGINE=fixed"])
    found = SimpleNamespace(
        files=[SimpleNamespace(file_id=file_id, pieces=[piece])],
        shown=1,
        total_matches=7,
        total_files=2,
        files_without_text=1,
    )
    asked = []

    class Grep:
        def __init__(self, session):
            pass

        def grep(self, **kwargs):
            asked.append(kwargs)
            return found

    monkeypatch.setattr(mcp_server, "GrepService", Grep)
    call.origins[file_id] = UPLOAD
    data, text = call.run("grep", pattern="CHAT_ENGINE")

    assert asked[0]["project_id"] == PROJECT_ID
    assert data["truncated"] is True
    assert data["files"][0]["filename"] == "notes.md"
    assert data["files"][0]["matches"] == [
        {"chunk_id": str(chunk_id), "lines": ["CHAT_ENGINE=fixed"]}
    ]
    assert "7 matching lines in 2 files" in text and "first 1" in text and "1 files have no" in text
    assert f"/Meetings/notes.md (direct_upload) file={file_id}" in text
    assert f"chunk={chunk_id}" in text


def test_read_file_names_the_file_and_says_how_to_read_on(call, monkeypatch):
    file_id = uuid4()
    call.origins[file_id] = DRIVE
    parts = {
        0: SimpleNamespace(
            content="First. ", offset=0, next_offset=7, total_chars=12, extracted=True
        ),
        7: SimpleNamespace(
            content="Last.", offset=7, next_offset=None, total_chars=12, extracted=True
        ),
    }

    class Text:
        def __init__(self, session):
            pass

        def read(self, project_id, requested, *, offset):
            assert (project_id, requested) == (PROJECT_ID, file_id)
            return parts[offset]

    monkeypatch.setattr(mcp_server, "FileTextService", Text)

    data, text = call.run("read_file", file_id=str(file_id))
    assert (data["filename"], data["source"]) == ("Plan.docx", "google_drive")
    assert (data["text_from"], data["next_offset"]) == ("extracted", 7)
    assert "offset=7" in text and "First." in text

    data, text = call.run("read_file", file_id=str(file_id), offset=7)
    assert data["content"] == "Last." and "next_offset" not in data
    assert "This is the end." in text
