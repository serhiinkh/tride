"""Jira tickets for the chat agent. They are offered only to a person who sees tickets.

A ticket becomes numbered sources like a file does. Each source starts with the ticket's status and
assignee, because an answer may only state what its sources say.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_OID, UUID, uuid5

from sqlalchemy.orm import Session

from api.services.search_service import SearchService
from api.vectors import TicketHit
from engine.dto import CitationDTO
from engine.providers.base import ToolSpec
from engine.readers import read_like
from engine.repositories import TicketTextRepository
from engine.services.jira_source_service import (
    JiraSourceNotFoundError,
    JiraSourceService,
    JiraTicketDTO,
    JiraTicketNameError,
    JiraTicketPageDTO,
    JiraTicketTextDTO,
)
from engine.services.ticket_text_service import split_text

if TYPE_CHECKING:
    from api.agents.chat_tools import ToolContext

SEARCH_TICKETS_TOOL = "search_tickets"
READ_TICKET_TOOL = "read_ticket"
# How many tickets `search` adds to its documents.
TICKETS_IN_SEARCH = 3
_DEFAULT_TOP_K = 5
_MAX_TOP_K = 10
# The research step sees about this much of one source.
_PART_CHARS = 1_100
_MAX_PARTS = 30

TICKET_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name=SEARCH_TICKETS_TOOL,
        description=(
            "Search the project's Jira tickets by meaning and by words. Returns numbered "
            "passages with the status and assignee as of the last sync."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Short search phrase, or a ticket key such as SHOP-12.",
                },
                "top_k": {
                    "type": "integer",
                    "description": f"How many tickets to return (1-{_MAX_TOP_K}).",
                },
            },
            "required": ["query"],
        },
    ),
    ToolSpec(
        name=READ_TICKET_TOOL,
        description=(
            "Read one whole Jira ticket as it is now, with its comments, as numbered passages."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "ticket": {
                    "type": "string",
                    "description": "A key such as SHOP-12, or a ticket_id from a search.",
                }
            },
            "required": ["ticket"],
        },
    ),
]


def has_tickets(session: Session, project_id: UUID, user_id: UUID | None) -> bool:
    """Whether this person sees any. Nobody else needs these tools."""
    return user_id is not None and TicketTextRepository(session).has_chunks(project_id)


def add_tickets(ctx: ToolContext, search: SearchService, query: str, top_k: int) -> int:
    """Search, and add what was found to the sources of this turn."""
    hits = search.search_tickets(project_id=ctx.project_id, query=query, top_k=top_k)
    ctx.ticket_sources += [_found(hit) for hit in hits]
    return len(hits)


def tool_search_tickets(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query", "")).strip()
    if not query:
        return {"error": "query is required"}
    top_k = max(1, min(int(args.get("top_k", _DEFAULT_TOP_K)), _MAX_TOP_K))
    return {"query": query, "count": add_tickets(ctx, SearchService(ctx.session), query, top_k)}


def tool_read_ticket(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.user_id is None:
        return {"error": "tickets are not available here"}
    name = str(args.get("ticket", "")).strip()
    # Reading from Jira commits, for example a renewed sign-in. The chat's own transaction must
    # not be committed or rolled back with it.
    with Session(ctx.session.get_bind(), expire_on_commit=False) as session:
        read_like(session, ctx.session)
        try:
            page, text = JiraSourceService(session).read_ticket(ctx.project_id, name, ctx.user_id)
        except JiraSourceNotFoundError:
            return {"error": "ticket not found"}
        except JiraTicketNameError as e:
            return {"error": str(e)}
    parts = _parts(page, text)
    ticket = text.ticket if text else page.ticket
    ctx.ticket_sources += [_source(ticket.id, ticket.title, _day(ticket), p) for p in parts]
    notes = []
    if text is None:
        notes.append("Jira could not be read now. This is from the last sync, without comments.")
    elif text.has_more_comments:
        notes.append("Jira has more comments than these.")
    if len(parts) == _MAX_PARTS:
        notes.append("The ticket is long, so the end may be missing.")
    return {"title": ticket.title, **({"note": " ".join(notes)} if notes else {})}


TICKET_TOOL_HANDLERS = {
    SEARCH_TICKETS_TOOL: tool_search_tickets,
    READ_TICKET_TOOL: tool_read_ticket,
}


def _found(hit: TicketHit) -> CitationDTO:
    text = hit.content.removeprefix(hit.title).strip()
    content = "\n\n".join(filter(None, [_facts(hit.status, hit.facts), text]))
    return _source(hit.card_id, hit.title, hit.date, content)


def _parts(page: JiraTicketPageDTO, text: JiraTicketTextDTO | None) -> list[str]:
    ticket, labels = (text.ticket, text.labels) if text else (page.ticket, page.labels)
    facts = _facts(ticket.status, ticket.summary)
    if labels:
        facts += f"\n\nLabels: {', '.join(labels)}"
    if text is None:
        body = [f"Summary: {page.summary}" if page.summary else "", page.description]
    else:
        # So that a saved answer still says when this was true.
        facts = f"Read from Jira on {datetime.now(timezone.utc):%Y-%m-%d}.\n\n{facts}"
        body = [text.description]
        # The newest first, because the end of a long ticket is left out.
        for comment in reversed(text.comments):
            day = f", {comment.created_at:%Y-%m-%d}" if comment.created_at else ""
            body.append(f"Comment by {comment.author or 'unknown'}{day}:\n\n{comment.text}")
    return split_text("\n\n".join([facts, *filter(None, body)]), _PART_CHARS)[:_MAX_PARTS]


def _facts(status: str | None, facts: str) -> str:
    return ". ".join(filter(None, [f"Status: {status}" if status else "", facts])) + "."


def _day(ticket: JiraTicketDTO) -> str | None:
    return f"{ticket.updated_at:%Y-%m-%d}" if ticket.updated_at else None


def _source(ticket_id: UUID, title: str, changed_on: str | None, content: str) -> CitationDTO:
    return CitationDTO(
        # Parts for search get new ids with each change. The same text must keep its number.
        chunk_id=uuid5(NAMESPACE_OID, f"{ticket_id}\n{content}"),
        ticket_id=ticket_id,
        filename=title,
        page_no=None,
        dates=f"last changed {changed_on}" if changed_on else None,
        content=content,
        score=0.0,
    )
