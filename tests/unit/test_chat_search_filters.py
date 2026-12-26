"""Chat search can be limited to a kind of document or a period."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.agents import chat_tools
from api.agents.graph import orchestrator
from engine.document_kinds import DOCUMENT_KINDS


@pytest.fixture
def world(monkeypatch):
    """Two documents. Records the filters and the searched files."""
    meeting = SimpleNamespace(
        file_id=uuid4(),
        filename="leadership.md",
        document_kind="meeting_notes",
        event_at=None,
        effective_at=datetime(2026, 3, 5, tzinfo=timezone.utc),
    )
    state = SimpleNamespace(meeting=meeting, found=[meeting], filters=[], searches=[], empty=False)

    class Repo:
        def __init__(self, session):
            pass

        def find_candidates(self, **kwargs):
            state.filters.append(kwargs)
            return state.found

    class Search:
        def __init__(self, session):
            pass

        def smart_search(self, *, user_query, file_ids, **kwargs):
            state.searches.append((user_query, file_ids))
            if file_ids is not None and state.empty:
                return []
            return [
                SimpleNamespace(file_id=meeting.file_id, page_no=1, score=0.5, content="We decided")
            ]

    monkeypatch.setattr(chat_tools, "DocumentMetadataRepository", Repo)
    monkeypatch.setattr(chat_tools, "SearchService", Search)
    monkeypatch.setattr(chat_tools, "_files_by_id", lambda *args: {})
    state.search = lambda **args: chat_tools.tool_search(
        chat_tools.ToolContext(project_id=uuid4(), session=object(), history_lines=[]), args
    )
    return state


@pytest.mark.parametrize(
    "query",
    ["latest operations review report", "update expense report rules", "June meeting date"],
)
def test_words_in_the_query_never_limit_the_search(world, query):
    result = world.search(query=query)

    assert world.searches == [(query, None)]
    assert world.filters == []
    assert "note" not in result


def test_kind_and_dates_limit_the_search(world):
    result = world.search(
        query="decisions",
        document_kinds=["decision", "meeting_notes"],
        date_from="2026-03-01",
        date_to="2026-03-31",
    )

    assert world.searches == [("decisions", [world.meeting.file_id])]
    filters = world.filters[0]
    assert filters["document_kinds"] == ["decision", "meeting_notes"]
    assert filters["event_at_start"] == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert filters["event_at_end"] == datetime(2026, 4, 1, tzinfo=timezone.utc)
    # No hidden cap, or matching documents would silently be left out.
    assert filters["limit"] is None
    assert result["filtered_files"] == [
        {"filename": "leadership.md", "document_kind": "meeting_notes", "date": "2026-03-05"}
    ]
    assert "search without filters" in result["note"]


def test_latest_keeps_the_newest_documents(world):
    world.search(query="topics", document_kinds=["meeting_notes"], latest=True)

    assert world.filters[0]["limit"] == chat_tools.LATEST_DOCUMENTS
    assert world.filters[0]["order_latest"] is True


def test_latest_alone_does_not_limit_the_search(world):
    world.search(query="topics", latest=True)

    assert world.searches == [("topics", None)]


@pytest.mark.parametrize("no_documents", [True, False])
def test_everything_is_searched_when_the_filter_finds_nothing(world, no_documents):
    if no_documents:
        world.found = []
    else:
        world.empty = True

    result = world.search(query="notice period", document_kinds=["contract"])

    assert world.searches[-1] == ("notice period", None)
    assert result["results"] and "all documents were searched" in result["note"]


def test_unknown_kinds_are_ignored_and_bad_dates_are_explained(world):
    world.search(query="x", document_kinds=["nonsense"])
    assert world.searches == [("x", None)]

    assert "2026-03-01" in world.search(query="x", date_from="March")["error"]


def test_model_is_told_about_the_filter():
    result = {
        "query": "q",
        "results": [],
        "note": "Nothing matched the filters, so all documents were searched.",
        "filtered_files": [{"filename": "a.md"}],
    }

    payload = json.loads(orchestrator._render_for_model("search", result, [], []))

    assert payload["note"].endswith("Nothing found.") and "filters" in payload["note"]
    assert payload["filtered_files"] == [{"filename": "a.md"}]


def test_search_tool_offers_exactly_the_known_kinds():
    spec = next(t for t in orchestrator.LOOP_TOOLS if t.name == "search")

    kinds = spec.parameters_schema["properties"]["document_kinds"]
    assert kinds["items"]["enum"] == list(DOCUMENT_KINDS)
