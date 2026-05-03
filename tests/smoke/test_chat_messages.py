"""Smoke tests for chat message send (the RAG glue).

These hit Gemini for real — they fail loudly if `GEMINI_API_KEY` isn't set.
The full-citation test additionally needs a running worker (`make worker`)
because it ingests a tiny document and waits for chunks to land."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import httpx
import pytest

INGEST_TIMEOUT_SECONDS = 90
POLL_INTERVAL_SECONDS = 1.0


def _make_chat(client: httpx.Client, project_id: str) -> str:
    r = client.post(f"/v1/projects/{project_id}/chats", json={})
    r.raise_for_status()
    return r.json()["id"]


def _parse_sse(lines: Iterable[str]) -> Iterator[dict]:
    """Tiny SSE reader: yields {"event": <name>, "data": <parsed json>} for
    each blank-line-separated block. Mirrors what the web client does."""
    event: str | None = None
    data_parts: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line == "":
            if event is not None:
                yield {"event": event, "data": json.loads("".join(data_parts))}
            event = None
            data_parts = []
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data_parts.append(line[len("data:") :].strip())


def test_send_message_returns_user_and_assistant(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """Even with no docs in the project, posting a message should still
    persist a user turn and an assistant turn (assistant will say it can't
    find context)."""
    chat_id = _make_chat(admin_session, admin_project)
    r = admin_session.post(
        f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
        json={"content": "What is in this project?"},
        timeout=60.0,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["role"] == "user"
    assert body["user"]["content"] == "What is in this project?"
    assert body["assistant"]["role"] == "assistant"
    assert body["assistant"]["content"], "expected non-empty LLM response"


def test_first_message_sets_chat_title(
    admin_session: httpx.Client, admin_project: str
) -> None:
    """The first user message becomes the chat's title (truncated)."""
    chat_id = _make_chat(admin_session, admin_project)
    question = "Explain the project's main objectives in detail."
    admin_session.post(
        f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
        json={"content": question},
        timeout=60.0,
    ).raise_for_status()
    chat = admin_session.get(
        f"/v1/projects/{admin_project}/chats/{chat_id}"
    ).json()["chat"]
    assert chat["title"] != "New chat"
    assert chat["title"].startswith("Explain")


def test_subsequent_messages_dont_change_title(
    admin_session: httpx.Client, admin_project: str
) -> None:
    chat_id = _make_chat(admin_session, admin_project)
    admin_session.post(
        f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
        json={"content": "First question?"},
        timeout=60.0,
    ).raise_for_status()
    title_after_first = admin_session.get(
        f"/v1/projects/{admin_project}/chats/{chat_id}"
    ).json()["chat"]["title"]

    admin_session.post(
        f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
        json={"content": "Follow-up question?"},
        timeout=60.0,
    ).raise_for_status()
    title_after_second = admin_session.get(
        f"/v1/projects/{admin_project}/chats/{chat_id}"
    ).json()["chat"]["title"]

    assert title_after_first == title_after_second


def test_other_users_cannot_send_to_my_chat(
    api_url: str,
    admin_session: httpx.Client,
    admin_project: str,
    make_user: Callable[..., dict],
) -> None:
    chat_id = _make_chat(admin_session, admin_project)

    other = make_user()
    admin_session.post(
        f"/v1/projects/{admin_project}/members", json={"email": other["email"]}
    ).raise_for_status()

    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        client.post(
            "/v1/auth/login",
            json={"email": other["email"], "password": other["password"]},
        ).raise_for_status()
        r = client.post(
            f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
            json={"content": "I shouldn't be able to do this"},
        )
        assert r.status_code == 404


def test_send_message_with_ingested_doc_returns_citations(
    admin_session: httpx.Client, admin_project: str, tmp_path: Path
) -> None:
    """Upload a doc, wait for ingestion, then ask a question that references it.
    Assistant message should carry non-empty citations sourced from the doc."""
    sample = (
        b"Tride is an AI knowledge layer for engineering teams. It connects "
        b"docs, decisions, and code, helping teams move fast while keeping "
        b"every recommendation grounded in real project context."
    )
    fp = tmp_path / "tride-pitch.txt"
    fp.write_bytes(sample)

    with fp.open("rb") as f:
        r = admin_session.post(
            f"/v1/projects/{admin_project}/files",
            files={"file": ("tride-pitch.txt", f, "text/plain")},
            data={"chunking_strategy": '{"type":"docling"}'},
        )
    r.raise_for_status()
    file_id = r.json()["id"]

    # Wait for ingestion to complete.
    deadline = time.time() + INGEST_TIMEOUT_SECONDS
    status = "in_progress"
    while time.time() < deadline:
        body = admin_session.get(
            f"/v1/projects/{admin_project}/files/{file_id}"
        ).json()
        status = body["attachments"][0]["status"]
        if status in ("completed", "failed"):
            break
        time.sleep(POLL_INTERVAL_SECONDS)
    if status != "completed":
        pytest.fail(f"ingestion did not complete (status={status}); is the worker running?")

    # Ask a question grounded in the doc.
    chat_id = _make_chat(admin_session, admin_project)
    r = admin_session.post(
        f"/v1/projects/{admin_project}/chats/{chat_id}/messages",
        json={"content": "What is Tride?"},
        timeout=60.0,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    citations = body["assistant"]["citations"]
    assert citations, "expected citations after asking about an ingested doc"
    assert citations[0]["filename"] == "tride-pitch.txt"
    assert "tride" in citations[0]["content"].lower()


def test_stream_message_emits_user_then_tokens_then_assistant(
    api_url: str, admin_session: httpx.Client, admin_project: str
) -> None:
    """SSE endpoint: order is one `user` event → ≥1 `token` events → one
    terminal `assistant` event. Both turns end up in the DB."""
    chat_id = _make_chat(admin_session, admin_project)
    with httpx.stream(
        "POST",
        f"{api_url}/v1/projects/{admin_project}/chats/{chat_id}/messages/stream",
        json={"content": "What is in this project?"},
        cookies=admin_session.cookies,
        timeout=60.0,
    ) as r:
        r.raise_for_status()
        events = list(_parse_sse(r.iter_lines()))

    assert events, "no SSE events received"
    assert events[0]["event"] == "user"
    assert events[0]["data"]["content"] == "What is in this project?"
    assert any(e["event"] == "token" for e in events)
    assert events[-1]["event"] == "assistant", events[-1]
    assert events[-1]["data"]["role"] == "assistant"
    assert events[-1]["data"]["content"], "assistant message empty"

    # Server-side persistence: both messages survive the stream.
    msgs = admin_session.get(
        f"/v1/projects/{admin_project}/chats/{chat_id}"
    ).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]


def test_stream_message_unknown_chat_returns_404(
    api_url: str, admin_session: httpx.Client, admin_project: str
) -> None:
    """Ownership is checked before the stream opens so 404 stays an HTTP 404."""
    r = httpx.post(
        f"{api_url}/v1/projects/{admin_project}/chats/00000000-0000-0000-0000-000000000000/messages/stream",
        json={"content": "anything"},
        cookies=admin_session.cookies,
        timeout=10.0,
    )
    assert r.status_code == 404
