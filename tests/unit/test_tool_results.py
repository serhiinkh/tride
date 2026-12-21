"""Per-action snapshots stay bounded, attributable, and identical live and saved."""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents.graph import runner, tools
from api.agents.graph.tool_results import (
    MAX_EXCERPT_CHARS,
    MAX_RESULT_ITEMS,
    MAX_SOURCE_CHARS,
    build_tool_result,
)
from api.routers.projects.chats import _message_to_out
from engine.dto import ChatMessageDTO, CitationDTO, ToolEventDTO


def source(content="A passage supporting this action", file_id=None):
    return CitationDTO(
        chunk_id=uuid4(),
        file_id=file_id or uuid4(),
        store_file_id=uuid4(),
        filename="handbook.pdf",
        page_no=2,
        folder_path="/Policies",
        content=content,
        score=0.01,
    )


def test_bounds_results_without_mutating_sources_or_losing_identity():
    original = source("Long source " * MAX_SOURCE_CHARS)
    result = build_tool_result("get_file_chunks", {}, [original] * (MAX_RESULT_ITEMS + 4))
    assert result.total == MAX_RESULT_ITEMS + 4
    assert len(result.items) == MAX_RESULT_ITEMS
    item = result.items[0]
    assert item.source.chunk_id == original.chunk_id
    assert item.source.page_no == 2
    assert len(item.source.content) == MAX_SOURCE_CHARS
    assert len(item.excerpt) <= MAX_EXCERPT_CHARS
    assert item.source_truncated
    assert len(original.content) > MAX_SOURCE_CHARS


def test_empty_results_and_unknown_old_results_are_distinct():
    assert build_tool_result("search", {"results": []}, []).items == []
    assert build_tool_result("get_file_chunks", {"chunks": []}, []).total == 0
    assert build_tool_result("unknown", {}, []) is None
    assert ToolEventDTO(id="old", name="search", summary="7 results").result is None


@pytest.mark.parametrize("name", ["search", "get_file_chunks", "list_files", "list_folders"])
def test_errors_never_expose_raw_details_as_result_items(name):
    assert build_tool_result(name, {"error": "private provider details"}, [source()]) is None


def test_metadata_results_are_not_fabricated_passages():
    result = build_tool_result(
        "search",
        {
            "results": [
                {
                    "filename": "meeting.md",
                    "folder_path": "/Meetings",
                    "content": "Metadata summary",
                }
            ]
        },
        [],
    )
    assert result.total == 1
    assert result.items[0].kind == "file"
    assert result.items[0].source is None
    assert result.items[0].excerpt == "Metadata summary"


def test_folder_and_file_outputs_keep_actual_items_and_root_count():
    folders = build_tool_result(
        "list_folders",
        {
            "folders": [{"name": "Policies", "path": "/Policies", "file_count": 3}],
            "root_file_count": 2,
        },
        [],
    )
    assert [(item.title, item.excerpt) for item in folders.items] == [
        ("Project root", "2 files"),
        ("Policies", "3 files"),
    ]
    files = build_tool_result(
        "list_files",
        {
            "files": [
                {
                    "filename": "policy.pdf",
                    "folder_path": "/Policies",
                    "summary": "The policy summary",
                }
            ]
        },
        [],
    )
    assert files.items[0].title == "policy.pdf"
    assert files.items[0].path == "/Policies"


def test_each_search_records_only_its_own_hits_and_preserves_cumulative_citations(monkeypatch):
    first, second = source("First result"), source("Second result")
    ctx = SimpleNamespace(session=object(), citations=[])
    queue = [first, second]

    def search(ctx, args):
        citation = queue.pop(0)
        ctx.citations.append(citation)
        return {"results": [{"content": citation.content}]}

    monkeypatch.setitem(tools.TOOL_HANDLERS, "search", search)
    monkeypatch.setattr(tools, "build_citations", lambda session, hits: list(hits))
    events, saved = [], []
    for number in [1, 2]:
        tools.run_tool(
            ctx, "search", {}, call_id=str(number), tool_events=saved, writer=events.append
        )
    snapshots = [event["result"] for event in events if event["event"] == "tool_result"]
    assert [len(result["items"]) for result in snapshots] == [1, 1]
    assert snapshots[0]["items"][0]["source"]["chunk_id"] == str(first.chunk_id)
    assert snapshots[1]["items"][0]["source"]["chunk_id"] == str(second.chunk_id)
    assert snapshots == [event.result.model_dump(mode="json") for event in saved]
    assert [citation["chunk_id"] for citation in events[-1]["citations"]] == [
        str(first.chunk_id),
        str(second.chunk_id),
    ]


def test_deep_read_snapshot_uses_the_returned_chunk_and_attachment(monkeypatch):
    original = source()
    ctx = SimpleNamespace(session=object(), citations=[])
    result = {
        "file_id": str(original.file_id),
        "chunks": [
            {
                "chunk_id": str(original.chunk_id),
                "store_file_id": str(original.store_file_id),
                "store_id": str(uuid4()),
                "content": original.content,
                "page_no": original.page_no,
            }
        ],
    }
    monkeypatch.setitem(tools.TOOL_HANDLERS, "get_file_chunks", lambda ctx, args: result)
    seen = []

    def build(session, hits):
        seen.extend(hits)
        return [original]

    monkeypatch.setattr(tools, "build_citations", build)
    saved, events = [], []
    returned = tools.run_tool(
        ctx, "get_file_chunks", {}, call_id="read", tool_events=saved, writer=events.append
    )
    assert returned is result
    assert seen[0].chunk_id == original.chunk_id
    assert seen[0].store_file_id == original.store_file_id
    assert saved[0].result.items[0].source == original
    assert events[-1]["result"] == saved[0].result.model_dump(mode="json")


def test_message_api_preserves_result_snapshots_after_json_round_trip():
    action = ToolEventDTO(
        id="search",
        name="search",
        summary="1 result",
        result=build_tool_result("search", {}, [source()]),
    )
    restored = ToolEventDTO.model_validate_json(action.model_dump_json())
    message = ChatMessageDTO(
        id=uuid4(),
        chat_id=uuid4(),
        role="assistant",
        content="Answer",
        created_at=datetime.now(timezone.utc),
        tool_events=[restored],
    )
    wire = _message_to_out(message)
    assert (
        wire.tool_events[0].result.items[0].source.chunk_id
        == action.result.items[0].source.chunk_id
    )
    assert wire.tool_events[0].result.items[0].excerpt == action.result.items[0].excerpt


def test_runner_fallback_preserves_live_result_snapshots(monkeypatch):
    snapshot = build_tool_result("search", {}, [source()]).model_dump(mode="json")
    frames = [
        ("custom", {"event": "tool_call", "id": "search", "name": "search", "arguments": {}}),
        (
            "custom",
            {
                "event": "tool_result",
                "id": "search",
                "name": "search",
                "summary": "1 result",
                "result": snapshot,
            },
        ),
        ("custom", {"event": "text_chunk", "text": "Answer"}),
    ]
    monkeypatch.setattr(
        runner, "COMPILED_GRAPH", SimpleNamespace(stream=lambda *args, **kwargs: iter(frames))
    )
    events = list(
        runner.GraphChatAgent(project_id=uuid4(), session=object(), history_lines=[]).run(
            [], "Question"
        )
    )
    assert events[-1].kind == "done"
    assert events[-1].data["tool_events"][0]["result"] == snapshot
