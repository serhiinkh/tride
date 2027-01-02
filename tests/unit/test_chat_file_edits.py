"""Chat prepares file edits. It never writes a file, and the person decides."""

from __future__ import annotations

import re
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from api.agents import edit_tools
from api.agents.chat_tools import ToolContext
from api.agents.edit_tools import EditError, apply_edits
from api.agents.graph import orchestrator, synthesizer, tools
from api.agents.graph.state import AgentState
from api.services.chat_service import _history_content
from api.services.file_service import (
    EditableTextUnsupportedError,
    FileNameInvalidError,
    FileNameTakenError,
    FolderNotFoundError,
)
from api.services.file_text_service import FileTextUnavailableError
from api.text_patch import apply_unified_diff, changed_text
from engine.dto import ToolEventDTO
from engine.providers.base import ToolCall, TurnToolCall
from engine.providers.cancellation import cancellation_scope

# Fixed, because it is part of test names, and parallel runs compare those.
FILE_ID = UUID("4a507f3a-970c-4c3a-af59-a3f8b80dd669")
TEXT = "# Plan\n\nLaunch on 1 May.\nOwner: Sam\n"


@pytest.fixture
def stored(monkeypatch):
    """One editable file and the suggestions made for it."""
    state = SimpleNamespace(
        text=TEXT, archived_at=None, editable=True, staged=[], extracted=None, notes=[]
    )

    class Files:
        def __init__(self, session):
            pass

        def get(self, project_id, file_id):
            return SimpleNamespace(
                id=file_id,
                filename="plan.md",
                folder_display_path="/",
                archived_at=state.archived_at,
            )

        def read_editable_text(self, project_id, file_id):
            if not state.editable:
                raise EditableTextUnsupportedError("plan.pdf")
            return state.text, "a" * 64

    class Suggestions:
        def __init__(self, session):
            pass

        def stage(self, **values):
            state.staged.append(values)
            return SimpleNamespace(id=uuid4(), title=values["title"])

    class Texts:
        def __init__(self, session):
            pass

        def extracted(self, project_id, file_id):
            if state.extracted is None:
                raise FileTextUnavailableError("still being processed")
            return state.extracted

    class Notes:
        def __init__(self, session):
            pass

        def texts(self, project_id, file_ids):
            return {file_ids[0]: state.notes} if state.notes else {}

    monkeypatch.setattr(edit_tools, "FileTextService", Texts)
    monkeypatch.setattr(edit_tools, "FileNoteService", Notes)
    monkeypatch.setattr(edit_tools, "FileService", Files)
    monkeypatch.setattr(edit_tools, "SuggestedUpdateService", Suggestions)
    return state


def _context(user_id=None) -> ToolContext:
    return ToolContext(
        project_id=uuid4(),
        session=SimpleNamespace(begin_nested=nullcontext),
        history_lines=[],
        user_id=user_id or uuid4(),
    )


def _edit(**values) -> dict:
    return {
        "file_id": str(FILE_ID),
        "title": "Move the launch",
        "edits": [{"find": "1 May", "replace": "8 May"}],
        **values,
    }


def test_edits_keep_everything_else_and_windows_line_ends() -> None:
    text = "a\r\n\r\nb  \r\nc"

    assert apply_edits(text, [{"find": "b  \nc", "replace": "b  \nd\ne"}]) == (
        "a\r\n\r\nb  \r\nd\r\ne"
    )


@pytest.mark.parametrize(
    ("edits", "message"),
    [
        ([], "at least one"),
        ("x", "at least one"),
        ([{"find": "missing", "replace": ""}], "not in the file"),
        ([{"find": "n", "replace": ""}], "times"),
        ([{"find": "", "replace": "x"}], "empty"),
        ([{"find": "Sam"}], "needs"),
        ([{"find": "Sam", "replace": "Sam"}], "change nothing"),
        ([{"find": "Sam", "replace": "\x00"}], "invalid character"),
    ],
)
def test_unclear_edits_are_refused(edits, message) -> None:
    with pytest.raises(EditError, match=message):
        apply_edits(TEXT, edits)


def test_propose_stores_a_suggestion_with_the_exact_change(stored) -> None:
    ctx = _context()

    result = edit_tools.tool_propose_edit(ctx, _edit(reason="Sam asked for it."))

    [suggestion] = stored.staged
    assert apply_unified_diff(TEXT, suggestion["patch"]) == TEXT.replace("1 May", "8 May")
    assert suggestion["source_user_id"] == ctx.user_id
    assert suggestion["source_client_id"] == "tride-chat"
    assert suggestion["reason"] == "Sam asked for it."
    assert (result["lines_added"], result["lines_removed"]) == (1, 1)


def test_second_change_to_the_same_file_is_refused(stored) -> None:
    ctx = _context()
    edit_tools.tool_propose_edit(ctx, _edit())

    assert "already prepared" in edit_tools.tool_propose_edit(ctx, _edit())["error"]
    assert len(stored.staged) == 1


def test_archived_and_unread_files_are_refused(stored) -> None:
    stored.archived_at = "2026-12-01"
    assert "archived" in edit_tools.tool_propose_edit(_context(), _edit())["error"]
    stored.archived_at, stored.editable = None, False
    assert "not available" in edit_tools.tool_propose_edit(_context(), _edit())["error"]
    assert "UUID" in edit_tools.tool_propose_edit(_context(), _edit(file_id="plan"))["error"]
    assert stored.staged == []


def test_long_file_is_read_in_parts(stored, monkeypatch) -> None:
    monkeypatch.setattr(edit_tools, "MAX_READ_CHARS", 12)
    stored.text = "one\r\ntwo\r\nthree\r\nfour"

    first = edit_tools.tool_read_file(_context(), {"file_id": str(FILE_ID)})
    rest = edit_tools.tool_read_file(
        _context(), {"file_id": str(FILE_ID), "start_line": first["next_start_line"]}
    )

    assert first["content"] + "\n" + rest["content"] == "one\ntwo\nthree\nfour"
    assert "next_start_line" not in rest


def _run_loop(monkeypatch, rounds, user_id, stop_after=None):
    requests = []

    class LLM:
        def generate_with_tools_stream(self, system, messages, specs, tool_choice="auto"):
            requests.append((system, list(messages), [s.name for s in specs]))
            for name, args in rounds[len(requests) - 1]:
                yield TurnToolCall(call=ToolCall(id="c", name=name, arguments=args))

    monkeypatch.setattr(orchestrator, "get_llm_provider", LLM)
    monkeypatch.setattr(tools, "has_tickets", lambda *_: False)
    state = AgentState(project_id=uuid4(), user_message="Move the launch to 8 May")
    events: list[dict] = []
    session = SimpleNamespace(begin_nested=nullcontext)
    config = {"configurable": {"session": session, "user_id": user_id}}
    return (
        state,
        requests,
        events,
        lambda: orchestrator.orchestrator_node(state, config, events.append),
    )


def test_loop_prepares_a_change_and_the_answer_says_it_waits(stored, monkeypatch) -> None:
    rounds = [
        [("read_file", {"file_id": str(FILE_ID)})],
        [("propose_edit", _edit())],
        [("answer", {})],
    ]
    state, requests, events, run = _run_loop(monkeypatch, rounds, uuid4())

    update = run()

    assert "Launch on 1 May." in requests[1][1][-1].content
    assert "has not changed" in requests[2][1][-1].content
    [proposal] = update["proposals"]
    assert proposal.filename == "plan.md"
    assert events[-1]["result"]["proposal"]["title"] == "Move the launch"
    prompt = synthesizer._build_user_prompt(state.model_copy(update=update))
    assert "No file has changed yet" in prompt
    assert "+Launch on 8 May." in prompt


def test_edit_tools_need_a_person(stored, monkeypatch) -> None:
    rounds = [[("answer", {})]]
    _, requests, _, run = _run_loop(monkeypatch, rounds, None)
    run()

    assert "propose_edit" not in requests[0][2]
    assert "propose_edit" not in requests[0][0]
    ctx = _context()
    ctx.user_id = None
    assert "not available" in edit_tools.tool_propose_edit(ctx, _edit())["error"]


def test_stop_while_preparing_still_reports_the_stored_change(stored) -> None:
    stop_requested = iter([False, True])
    events: list[dict] = []
    recorded: list[ToolEventDTO] = []
    with cancellation_scope(lambda: next(stop_requested)):
        tools.run_tool_with_sources(
            _context(),
            "propose_edit",
            _edit(),
            call_id="x",
            tool_events=recorded,
            writer=events.append,
        )

    assert len(stored.staged) == 1
    assert events[-1]["result"]["proposal"]["filename"] == "plan.md"


def test_next_question_can_refer_to_the_prepared_change() -> None:
    proposal = {"filename": "plan.md", "patch": "+Launch on 8 May.\n"}
    message = SimpleNamespace(
        role="assistant",
        status="completed",
        content="Done.",
        tool_events=[{"result": None}, {"result": {"proposal": proposal}}],
    )

    text = _history_content(message)

    assert text.startswith("Done.")
    assert "+Launch on 8 May." in text


def _suggestions(monkeypatch, *statuses) -> dict:
    """Existing suggestions for one file, and the filters they were asked with."""
    asked: dict = {}
    rows = [
        SimpleNamespace(
            id=uuid4(),
            target_file_id=FILE_ID,
            target_file_sha256="a" * 64,
            status=status,
            title=f"Change {number}",
            reason="The date is old.",
            patch="--- a\n+++ b\n@@ -1 +1 @@\n-1 May\n+8 May\n",
            dismissal_reason="Not agreed" if status == "dismissed" else None,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for number, status in enumerate(statuses)
    ]

    class Suggestions:
        def __init__(self, session):
            pass

        def list(self, project_id, **filters):
            asked.update(filters, project_id=project_id)
            return rows

        def conflicting_ids(self, project_id, listed):
            return {row.id for row in listed if row.status == "open"}

    class Files:
        def __init__(self, session):
            pass

        def find_many_by_ids(self, ids):
            return [SimpleNamespace(id=FILE_ID, filename="plan.md", sha256="b" * 64)]

    monkeypatch.setattr(edit_tools, "SuggestedUpdateService", Suggestions)
    monkeypatch.setattr(edit_tools, "FileRepository", Files)
    return asked


def test_existing_suggestions_reach_the_answer_and_get_cards(monkeypatch) -> None:
    _suggestions(monkeypatch, "open", "dismissed")
    rounds = [[("list_suggested_updates", {"status": "all"})], [("answer", {})]]
    state, requests, events, run = _run_loop(monkeypatch, rounds, uuid4())

    update = run()

    assert "+8 May" in requests[1][1][-1].content
    # Only the open one can still be decided.
    assert [s["title"] for s in events[-1]["result"]["suggestions"]] == ["Change 0"]
    prompt = synthesizer._build_user_prompt(state.model_copy(update=update))
    assert "plan.md: Change 0 (open)" in prompt
    assert "can no longer be applied" in prompt
    assert "Dismissed because: Not agreed" in prompt


def test_answer_is_told_when_there_are_no_suggestions(monkeypatch) -> None:
    asked = _suggestions(monkeypatch)
    rounds = [[("list_suggested_updates", {})], [("answer", {})]]
    state, _, _, run = _run_loop(monkeypatch, rounds, uuid4())

    prompt = synthesizer._build_user_prompt(state.model_copy(update=run()))

    assert asked["status"] == "open"
    assert asked["project_id"] == state.project_id
    assert "There are none." in prompt


def test_suggestion_filters(monkeypatch) -> None:
    asked = _suggestions(monkeypatch)

    edit_tools.tool_list_suggested_updates(
        _context(), {"status": "applied", "file_id": str(FILE_ID)}
    )

    assert (asked["status"], asked["target_file_id"]) == ("resolved", FILE_ID)
    for bad in ({"status": "new"}, {"file_id": "plan"}):
        assert "must be" in edit_tools.tool_list_suggested_updates(_context(), bad)["error"]


def test_long_suggestion_list_stays_readable_for_the_model(monkeypatch) -> None:
    _suggestions(monkeypatch, *["open"] * 30)

    result = edit_tools.tool_list_suggested_updates(_context(), {})

    assert (len(result["suggested_updates"]), result["total"]) == (20, 30)
    rendered = orchestrator._render_for_model("list_suggested_updates", result, [], [])
    assert "truncated" not in rendered


def test_next_question_can_refer_to_listed_suggestions() -> None:
    shown = [{"filename": "plan.md", "title": "Move the launch"}]
    message = SimpleNamespace(
        role="assistant",
        status="completed",
        content="One is open.",
        tool_events=[{"result": {"suggestions": shown}}],
    )

    assert "- plan.md: Move the launch" in _history_content(message)


# --- New files ---


@pytest.fixture
def folders(monkeypatch):
    """A project with one folder and one uploaded file, `taken.md`."""
    meetings = uuid4()

    class Files:
        def __init__(self, session):
            pass

        def find_folder_by_path(self, project_id, path):
            if path.strip("/") not in ("", "Meetings"):
                raise FolderNotFoundError(f"folder {path!r} not found")
            return meetings if path.strip("/") else None

        def check_new_text_file(self, project_id, filename, folder_id):
            if filename == "taken.md":
                raise FileNameTakenError(SimpleNamespace(id=FILE_ID, filename=filename))
            if not filename.endswith((".md", ".txt")):
                raise FileNameInvalidError("filename must end in .md or .txt")
            return filename

    monkeypatch.setattr(edit_tools, "FileService", Files)
    return meetings


def test_loop_prepares_a_new_file_and_the_answer_says_it_waits(folders, monkeypatch) -> None:
    draft = {"filename": "Buy cat.md", "content": "Buy cat\n", "folder_path": "Meetings"}
    rounds = [[("propose_file", draft)], [("answer", {})]]
    state, requests, events, run = _run_loop(monkeypatch, rounds, uuid4())

    update = run()

    assert "does not exist yet" in requests[1][1][-1].content
    saved = events[-1]["result"]["draft"]
    assert (saved["folder_id"], saved["folder_path"]) == (str(folders), "/Meetings/")
    assert (saved["content"], saved["created_file_id"]) == ("Buy cat\n", None)
    prompt = synthesizer._build_user_prompt(state.model_copy(update=update))
    assert "None exists yet" in prompt
    assert "/Meetings/Buy cat.md:\nBuy cat" in prompt


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"content": " "}, "content is required"),
        ({"content": "\x00"}, "invalid character"),
        ({"content": "x" * 40_001}, "at most 40000"),
        ({"filename": "a.pdf"}, "must end in"),
        ({"folder_path": "/Nope/"}, "list_folders"),
        ({"filename": "taken.md"}, f"as file {FILE_ID}.*propose_edit"),
    ],
)
def test_model_is_told_why_a_file_cannot_be_prepared(folders, values, message) -> None:
    result = edit_tools.tool_propose_file(
        _context(), {"filename": "a.md", "content": "x", **values}
    )

    assert re.search(message, result["error"])


def test_same_new_file_is_prepared_once_and_needs_a_person(folders) -> None:
    ctx = _context()
    edit_tools.tool_propose_file(ctx, {"filename": "a.md", "content": "x"})
    again = edit_tools.tool_propose_file(ctx, {"filename": "A.md", "content": "x"})
    ctx.user_id = None

    assert "already prepared" in again["error"]
    refused = edit_tools.tool_propose_file(ctx, {"filename": "b.md", "content": "x"})
    assert "not available" in refused["error"]


@pytest.mark.parametrize(
    ("created", "text"), [(None, "has not created it"), (str(FILE_ID), f"as file {FILE_ID}")]
)
def test_next_question_knows_whether_the_new_file_exists(created, text) -> None:
    draft = {"filename": "a.md", "content": "Buy cat", "created_file_id": created}
    message = SimpleNamespace(
        role="assistant",
        status="completed",
        content="Ready.",
        tool_events=[{"result": {"draft": draft}}],
    )

    content = _history_content(message)

    assert text in content
    assert content.endswith("Buy cat")


def test_a_suggestion_is_found_by_its_title(monkeypatch) -> None:
    _suggestions(monkeypatch, "open", "open")

    result = edit_tools.tool_list_suggested_updates(_context(), {"title": " change  1 "})

    assert [row["title"] for row in result["suggested_updates"]] == ["Change 1"]
    assert "same lines changed" in result["suggested_updates"][0]["outdated"]


def test_a_new_version_names_the_suggestion_it_replaces(stored) -> None:
    old = uuid4()
    edit_tools.tool_propose_edit(_context(), _edit(replaces_suggested_update_id=str(old)))
    assert stored.staged[0]["replaces_id"] == old

    result = edit_tools.tool_propose_edit(_context(), _edit(replaces_suggested_update_id="x"))
    assert "must be a UUID" in result["error"]


def test_a_pdf_gets_the_change_as_a_note(stored, monkeypatch) -> None:
    stored.editable = False
    stored.extracted = "Price list\nThe team plan costs 18 USD."
    stored.notes = ["Note added to plan.pdf"]
    change = {
        "find": "The team plan costs 18 USD.",
        "replace": "The team plan costs 20 USD.\nYearly plans get 10 percent off.",
    }
    rounds = [
        [("read_file", {"file_id": str(FILE_ID)})],
        [("propose_edit", _edit(edits=[change]))],
        [("answer", {})],
    ]
    state, requests, _, run = _run_loop(monkeypatch, rounds, uuid4())

    update = run()

    read = requests[1][1][-1].content
    assert '"read_only": true' in read
    assert "Note added to plan.pdf" in read
    assert "Applying adds this as a note" in requests[2][1][-1].content
    [suggestion] = stored.staged
    assert changed_text(suggestion["patch"]) == (
        "The team plan costs 18 USD.",
        "The team plan costs 20 USD.\nYearly plans get 10 percent off.",
    )
    prompt = synthesizer._build_user_prompt(state.model_copy(update=update))
    assert "(as a note): Move the launch" in prompt


def test_a_line_added_at_the_end_of_a_pdf_is_the_whole_note(stored) -> None:
    stored.editable, stored.extracted = False, "Costs 18 USD."
    added = {"find": "Costs 18 USD.", "replace": "Costs 18 USD.\nYearly plans cost less."}

    edit_tools.tool_propose_edit(_context(), _edit(edits=[added]))

    assert changed_text(stored.staged[0]["patch"]) == ("", "Yearly plans cost less.")
