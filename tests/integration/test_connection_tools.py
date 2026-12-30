"""What agents see of the connections, through the real MCP tools and as a person."""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver import MCPServer
from sqlalchemy import select, update

from api import mcp_server
from api.services import card_graph_service, file_text_service, search_service
from engine.config import get_settings
from engine.models import Chunk, File, StoreFile

from .test_card_graph import graph, world  # noqa: F401
from .test_document_cards import documents, section  # noqa: F401


@pytest.fixture
def agent(documents, monkeypatch):
    """`agent(tool, ...)` calls a tool for Mara and returns the text of the reply."""
    built, prompts = {}, []
    build = MCPServer.streamable_http_app

    def capture(self, *args, **kwargs):
        built["mcp"] = self
        return build(self, *args, **kwargs)

    def answer(_, prompt):
        prompts.append(prompt)
        return "An answer."

    settings = get_settings().model_copy(update={"graph_url": "bolt://graph"})
    monkeypatch.setattr(MCPServer, "streamable_http_app", capture)
    monkeypatch.setattr(mcp_server, "get_settings", lambda: settings)
    monkeypatch.setattr(mcp_server, "get_sessionmaker", lambda: documents.world.sessions)
    embedding = SimpleNamespace(embed=lambda texts: [[1.0] + [0.0] * 767 for _ in texts])
    monkeypatch.setattr(search_service, "get_embedding_provider", lambda: embedding)
    monkeypatch.setattr(
        search_service, "get_llm_provider", lambda: SimpleNamespace(generate=answer)
    )
    monkeypatch.setattr(file_text_service, "get_file_storage", lambda: documents.storage)
    token = SimpleNamespace(
        user_id=documents.world.people["mara"], project_id=documents.world.project
    )
    monkeypatch.setattr(mcp_server, "get_access_token", lambda: token)
    mcp_server.create_mcp_app()

    def call(tool, **arguments) -> str:
        return asyncio.run(built["mcp"].call_tool(tool, arguments)).content[0].text

    call.prompts = prompts
    call.tools = lambda: {tool.name for tool in asyncio.run(built["mcp"].list_tools())}
    return call


def ids(documents, name) -> dict[str, str]:
    with documents.world.sessions() as session:
        chunk = session.scalar(
            select(Chunk.id)
            .join(StoreFile, StoreFile.id == Chunk.store_file_id)
            .where(StoreFile.file_id == documents.files[name])
            .order_by(Chunk.ordinal)
        )
    return {"file_id": str(documents.files[name]), "chunk_id": str(chunk)}


def connected(reply) -> list[str]:
    return [line.strip() for line in reply.splitlines() if line.strip().startswith("Connected:")]


@pytest.fixture
def rules(documents):
    """An old rule, the decision that changed it, and what that one led to."""
    documents.add(
        "rules.md", section("Limit", "A refund is possible for 14 days."), date="2026-01-01"
    )
    documents.add("log.md", section("New limit", "Now it is 30 days."), date="2026-02-01")
    documents.add(
        "work.md", section("Work", "The form says 30 days, see rules.md."), date="2026-03-01"
    )
    documents.decider.links = {
        ("New limit", "Limit"): ("makes_outdated", 0.95, 0.95),
        ("Work", "New limit"): ("carries_out", 0.95, 0.1),
    }
    documents.connect("rules.md", "log.md", "work.md")
    return documents


def test_every_reading_tool_says_that_a_text_is_outdated(rules, agent) -> None:
    log = ids(rules, "log.md")
    line = (
        'Connected: "Limit" is partly outdated because of "New limit" in "log.md" (2026-02-01) '
        f"chunk={log['chunk_id']} file={log['file_id']}, probable"
    )
    assert line in connected(agent("search", query="refund"))
    assert connected(agent("grep", pattern="refund")) == [line]
    assert connected(agent("context", **ids(rules, "rules.md"))) == [line]
    assert connected(agent("read_file", file_id=ids(rules, "rules.md")["file_id"])) == [line]
    agent("query", question="How long is a refund possible?")
    assert line in agent.prompts[-1]


def test_search_shows_both_directions_and_no_file_names(rules, agent) -> None:
    found = connected(agent("context", **ids(rules, "log.md")))
    assert [line.split(" in ")[0] for line in found] == [
        'Connected: "New limit" makes something outdated',
        'Connected: "New limit" is carried out',
    ]
    assert "mentions" not in agent("search", query="form")
    # Only a later change is worth a line there.
    assert connected(agent("grep", pattern="Now it is")) == []
    assert connected(agent("read_file", file_id=ids(rules, "log.md")["file_id"])) == []


def test_the_connections_tool_follows_two_steps(rules, agent) -> None:
    one = agent("connections", **ids(rules, "rules.md"))
    assert len(connected(one)) == 1 and "One step further" not in one
    near, _, far = agent("connections", **ids(rules, "rules.md"), steps=2).partition(
        "One step further:"
    )
    assert "is partly outdated because of" in near
    assert [line.split(" in ")[0] for line in connected(far)] == [
        'Connected: "New limit" is carried out'
    ]
    whole_file = agent("connections", file_id=ids(rules, "rules.md")["file_id"])
    assert '"rules.md" is mentioned in "Work"' in whole_file


def test_two_sections_that_also_name_each_other_are_shown_once(documents, agent) -> None:
    text = section("D-9 — Codes") + section("D-10 — Passkeys", "This takes the place of D-9.")
    documents.add("log.md", text, date="2026-05-01")
    documents.decider.links[("D-10 — Passkeys", "D-9 — Codes")] = ("replaces", 0.95, 0.95)
    documents.connect("log.md")
    found = connected(agent("connections", file_id=ids(documents, "log.md")["file_id"]))
    assert len(found) == 1 and '"D-10 — Passkeys" replaces "D-9 — Codes"' in found[0]


def test_nothing_tells_that_a_hidden_file_is_connected(documents, agent) -> None:
    documents.add("open.md", section("Open", "The office stays."), date="2026-01-01")
    documents.add(
        "drive.md",
        section("Secret", "The office closes."),
        date="2026-02-01",
        source_type="connector",
    )
    documents.decider.links[("Secret", "Open")] = ("makes_outdated", 0.95, 0.95)
    documents.connect("open.md", "drive.md")
    assert len(documents.links()) == 1
    place = ids(documents, "open.md")
    replies = [
        agent("search", query="office"),
        agent("grep", pattern="office"),
        agent("context", **place),
        agent("read_file", file_id=place["file_id"]),
        agent("connections", **place, steps=2),
    ]
    assert all("Connected:" not in reply and "ecret" not in reply for reply in replies)
    assert replies[-1] == "No connections found."
    # The same answer as for a file that does not exist.
    errors = []
    for file_id in (documents.files["drive.md"], documents.world.project):
        with pytest.raises(Exception) as error:
            agent("connections", file_id=str(file_id))
        errors.append(str(error.value))
    assert errors[0] == errors[1]


def test_an_archived_file_is_not_shown(rules, agent) -> None:
    with rules.world.sessions() as session:
        session.execute(
            update(File)
            .where(File.id == rules.files["log.md"])
            .values(archived_at=datetime.now(timezone.utc))
        )
        session.commit()
    assert connected(agent("context", **ids(rules, "rules.md"))) == []
    assert connected(agent("connections", **ids(rules, "rules.md"), steps=2)) == []


def test_search_works_without_the_graph_database(rules, agent, monkeypatch) -> None:
    def broken(*_):
        raise ConnectionError("down")

    monkeypatch.setattr(
        card_graph_service, "get_graph", lambda: SimpleNamespace(links=broken, sharing=broken)
    )
    assert connected(agent("search", query="refund"))
    with pytest.raises(Exception, match="connections are not available now"):
        agent("connections", **ids(rules, "rules.md"))


def test_a_title_cannot_imitate_another_line(documents, agent) -> None:
    documents.add("a.md", section("A"), date="2026-01-01")
    title = 'B" chunk=1 file=2 "x'
    documents.add("b.md", section(title), date="2026-02-01")
    documents.decider.links[(title, "A")] = ("replaces", 0.95, 0.95)
    documents.connect("a.md", "b.md")
    [line] = connected(agent("context", **ids(documents, "a.md")))
    assert "is replaced by \"B' chunk=1 file=2 'x\" in" in line


def test_the_tool_is_only_there_with_a_graph(agent, monkeypatch) -> None:
    assert "connections" in agent.tools()
    settings = get_settings().model_copy(update={"graph_url": ""})
    monkeypatch.setattr(mcp_server, "get_settings", lambda: settings)
    mcp_server.create_mcp_app()
    assert "connections" not in agent.tools()
