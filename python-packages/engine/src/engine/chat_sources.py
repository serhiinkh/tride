"""Leave saved excerpts of some files and tickets out of chat answers. The answers themselves
stay."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any
from uuid import UUID

UNAVAILABLE_SOURCE = "Source not available"


def cited_file_ids(
    citations: list[dict[str, Any]] | None, tool_events: list[dict[str, Any]] | None
) -> set[str]:
    found = {str(citation.get("file_id") or "") for citation in citations or []}
    for event in tool_events or []:
        found.add(_requested_file_id(event))
        result = event.get("result") or {}
        for item in result.get("items") or []:
            found.add(_item_file_id(item))
        for reference in [result.get("proposal"), *(result.get("suggestions") or [])]:
            if reference:
                found.add(str(reference["file_id"]))
    return found - {""}


def cited_ticket_ids(
    citations: list[dict[str, Any]] | None, tool_events: list[dict[str, Any]] | None
) -> set[str]:
    found = {str(citation.get("ticket_id") or "") for citation in citations or []}
    for event in tool_events or []:
        found |= _event_ticket_ids(event)
    return found - {""}


def without_sources(
    citations: list[dict[str, Any]] | None,
    tool_events: list[dict[str, Any]] | None,
    source_ids: Collection[str],
    filenames: Collection[str] = (),
) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
    """Copies without the excerpts of these files and tickets. Citations keep their place, because
    `[N]` in an answer counts them. `filenames` finds results saved before they had a file id."""
    if citations:
        citations = [
            {
                **citation,
                "filename": UNAVAILABLE_SOURCE,
                "folder_path": "/",
                "page_no": None,
                "dates": None,
                "content": "",
                "checks": [],
            }
            if str(citation.get("ticket_id") or citation.get("file_id")) in source_ids
            else citation
            for citation in citations
        ]
    if tool_events:
        tool_events = [_event_without(event, source_ids, filenames) for event in tool_events]
    return citations, tool_events


def _event_without(
    event: dict[str, Any], source_ids: Collection[str], filenames: Collection[str]
) -> dict[str, Any]:
    is_ticket_read = event.get("name") == "read_ticket"
    if _requested_file_id(event) in source_ids or (
        is_ticket_read and not _event_ticket_ids(event).isdisjoint(source_ids)
    ):
        # The model asked for this file or ticket, so its request and the summary can name or quote it.
        event = {**event, "arguments": {}, "summary": UNAVAILABLE_SOURCE}
    result = event.get("result")
    if not result:
        return event

    def stays(item: dict[str, Any]) -> bool:
        source_id = str(item.get("ticket_id") or "") or _item_file_id(item)
        if source_id:
            return source_id not in source_ids
        return item.get("kind") != "file" or item.get("title") not in filenames

    items = result.get("items") or []
    kept = [item for item in items if stays(item)]
    proposal = result.get("proposal")
    if proposal and str(proposal["file_id"]) in source_ids:
        proposal = None
    return {
        **event,
        "result": {
            **result,
            "items": kept,
            "total": max(0, (result.get("total") or 0) - (len(items) - len(kept))),
            "proposal": proposal,
            "suggestions": [
                s for s in result.get("suggestions") or [] if str(s["file_id"]) not in source_ids
            ],
        },
    }


def _event_ticket_ids(event: dict[str, Any]) -> set[str]:
    items = (event.get("result") or {}).get("items") or []
    return {str(item["ticket_id"]) for item in items if item.get("ticket_id")}


def _requested_file_id(event: dict[str, Any]) -> str:
    try:
        return str(UUID(str((event.get("arguments") or {}).get("file_id"))))
    except ValueError:
        # Written by a model, so it can be anything.
        return ""


def _item_file_id(item: dict[str, Any]) -> str:
    source = item.get("source") or {}
    return str(item.get("file_id") or source.get("file_id") or "")
