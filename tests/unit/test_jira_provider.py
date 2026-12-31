from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from engine.connectors.google_drive import OAuthClientCredentials
from engine.connectors.jira import (
    JiraAccessEndedError,
    JiraAPIError,
    JiraBusyError,
    JiraProvider,
)
from engine.connectors.jira_text import to_markdown

SITE = "1324a887-45db-1bf4-1e99-ef0ff456d421"
VALID = {
    "access_token": "access-1",
    "refresh_token": "refresh-1",
    "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).timestamp(),
}


def _provider(*answers: httpx.Response) -> tuple[JiraProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []
    left = list(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return left.pop(0)

    provider = JiraProvider(
        httpx.Client(transport=httpx.MockTransport(handler)),
        oauth_client=lambda: OAuthClientCredentials("client-1", "secret-1"),
    )
    return provider, requests


def _page(*issues: dict, **more: object) -> httpx.Response:
    return httpx.Response(200, json={"issues": list(issues), **more})


def _text(text: str, *marks: dict) -> dict:
    return {"type": "text", "text": text, "marks": list(marks)}


def _paragraph(*content: dict) -> dict:
    return {"type": "paragraph", "content": list(content)}


def test_sign_in_asks_only_for_reading() -> None:
    provider, _ = _provider()

    query = parse_qs(urlsplit(provider.authorization_url(state="state-1")).query)

    assert query["scope"] == ["read:jira-work read:jira-user offline_access"]
    assert query["state"] == ["state-1"]
    assert query["redirect_uri"][0].endswith("/v1/connectors/jira/callback")


def test_requests_carry_the_name_of_tride(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []

    def answer(_transport, request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["User-Agent"])
        return httpx.Response(200, json=[])

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", answer)
    provider = JiraProvider(oauth_client=lambda: OAuthClientCredentials("id", "secret"))
    provider.list_sites({"access_token": "made-up"})
    assert seen == ["Tride"]


def test_valid_access_is_not_renewed() -> None:
    provider, requests = _provider()

    assert provider.fresh_credentials(VALID) is VALID
    assert requests == []


def test_renewed_access_carries_the_new_refresh_token() -> None:
    answer = {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600}
    provider, requests = _provider(httpx.Response(200, json=answer))

    renewed = provider.fresh_credentials({**VALID, "expires_at": 1, "account_id": "a"})

    assert json.loads(requests[0].content)["refresh_token"] == "refresh-1"
    assert renewed["refresh_token"] == "refresh-2"
    assert renewed["account_id"] == "a"
    assert provider.fresh_credentials(renewed) is renewed


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (400, {"error": "invalid_grant"}),
        (403, {"error": "invalid_grant"}),
        (
            403,
            {"error": "unauthorized_client", "error_description": "refresh_token is invalid"},
        ),
    ],
)
def test_refused_renewal_needs_a_new_sign_in(status: int, answer: dict) -> None:
    provider, _ = _provider(httpx.Response(status, json=answer))

    with pytest.raises(JiraAccessEndedError):
        provider.fresh_credentials({**VALID, "expires_at": 1})


def test_only_jira_sites_are_listed() -> None:
    provider, _ = _provider(
        httpx.Response(
            200,
            json=[
                {"id": SITE, "name": "A", "url": "https://a", "scopes": ["read:jira-work"]},
                {"id": "wiki", "name": "B", "url": "https://b", "scopes": ["read:page"]},
            ],
        )
    )

    assert [site.id for site in provider.list_sites(VALID)] == [SITE]


def test_projects_are_read_page_by_page() -> None:
    provider, requests = _provider(
        httpx.Response(
            200, json={"values": [{"id": "1", "key": "PAY", "name": "Pay"}], "isLast": False}
        ),
        httpx.Response(
            200, json={"values": [{"id": "2", "key": "OPS", "name": "Ops"}], "isLast": True}
        ),
    )

    assert [project.key for project in provider.list_projects(VALID, SITE)] == ["PAY", "OPS"]
    assert requests[1].url.params["startAt"] == "1"


def test_ticket_is_read_without_what_other_people_may_not_see() -> None:
    fields = {
        "summary": "Refund limit",
        "description": {"type": "doc", "content": [_paragraph(_text("30 days"))]},
        "issuetype": {"name": "Task"},
        "status": {"name": "Shipped", "statusCategory": {"key": "done"}},
        "assignee": None,
        "labels": ["billing"],
        "project": {"id": "10000"},
        "parent": {"key": "PAY-1"},
        "issuelinks": [
            {
                "type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"},
                "inwardIssue": {"id": "9", "key": "SEC-9", "fields": {"summary": "Secret"}},
            }
        ],
        "comment": {
            "total": 5,
            "comments": [
                {"id": "1", "body": "Open", "created": "2026-12-30T10:00:00.000+0100"},
                {"id": "2", "body": "Role", "visibility": {"type": "role", "value": "Admins"}},
                {"id": "3", "body": "Internal", "jsdPublic": False},
                {"id": "4", "body": "Public", "jsdPublic": True},
            ],
        },
        "updated": "2026-12-30T10:00:00.000+0000",
    }
    provider, _ = _provider(_page({"id": "7", "key": "PAY-7", "fields": fields}, isLast=True))

    [ticket] = provider.tickets(VALID, SITE, "10000")

    assert (ticket.key, ticket.title, ticket.description) == ("PAY-7", "Refund limit", "30 days")
    assert ticket.is_done and ticket.parent_key == "PAY-1" and ticket.assignee == ""
    assert [(link.words, link.ticket_key) for link in ticket.links] == [("is blocked by", "SEC-9")]
    assert "Secret" not in repr(ticket)
    assert [comment.text for comment in ticket.comments] == ["Open", "Public"]
    assert ticket.comments[0].created_at == datetime(2026, 12, 30, 9, tzinfo=timezone.utc)
    assert ticket.has_more_comments


def test_changes_are_asked_by_length_of_time_and_rounded_up() -> None:
    provider, requests = _provider(_page(isLast=True))

    assert list(provider.tickets(VALID, SITE, "1", changed_within=timedelta(seconds=61))) == []
    jql = json.loads(requests[0].content)["jql"]
    assert jql == 'project = 1 AND updated >= "-2m" ORDER BY key ASC'


def test_visible_tickets_are_collected_from_all_pages() -> None:
    provider, requests = _provider(
        _page({"id": "1"}, {"id": "2"}, nextPageToken="next"), _page({"id": "3"}, isLast=True)
    )

    assert provider.visible_ticket_ids(VALID, SITE, "1") == {"1", "2", "3"}
    assert json.loads(requests[1].content)["nextPageToken"] == "next"


@pytest.mark.parametrize(
    "answers",
    [
        [httpx.Response(200, json={})],
        [_page({"id": "1"}, isLast=False)],
        [_page({"id": "1"}, nextPageToken="a"), _page({"id": "1"}, nextPageToken="a")],
        [_page({"id": "1"}, nextPageToken="a"), httpx.Response(500)],
    ],
)
def test_an_incomplete_list_is_an_error(answers: list[httpx.Response]) -> None:
    """Otherwise the missing tickets would look deleted or hidden."""
    provider, _ = _provider(*answers)

    with pytest.raises(JiraAPIError):
        provider.visible_ticket_ids(VALID, SITE, "1")


@pytest.mark.parametrize("project_id", ["1 OR project = 2", "", "PAY", "1\n"])
def test_project_id_cannot_change_the_search(project_id: str) -> None:
    provider, requests = _provider()

    with pytest.raises(ValueError):
        provider.visible_ticket_ids(VALID, SITE, project_id)
    assert requests == []


def test_site_id_cannot_change_the_address() -> None:
    provider, requests = _provider()

    with pytest.raises(ValueError):
        provider.account(VALID, "../../other")
    assert requests == []


def test_too_many_requests_names_the_waiting_time() -> None:
    provider, _ = _provider(httpx.Response(429, headers={"Retry-After": "30"}))

    with pytest.raises(JiraBusyError) as error:
        provider.account(VALID, SITE)
    assert error.value.retry_after == 30


def test_errors_do_not_repeat_what_jira_sent() -> None:
    provider, _ = _provider(httpx.Response(400, text="private ticket text"))

    with pytest.raises(JiraAPIError) as error:
        provider.account(VALID, SITE)
    assert "private" not in str(error.value)


def test_description_becomes_markdown() -> None:
    def item(*content: dict) -> dict:
        return {"type": "listItem", "content": list(content)}

    def row(kind: str, *cells: str) -> dict:
        return {
            "type": "tableRow",
            "content": [{"type": kind, "content": [_paragraph(_text(cell))]} for cell in cells],
        }

    document = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [_text("Rules")]},
            _paragraph(
                _text("Limit is "),
                _text("30 days ", {"type": "strong"}),
                _text("see "),
                _text("plan", {"type": "link", "attrs": {"href": "https://example.com/plan"}}),
                {"type": "hardBreak"},
                {"type": "mention", "attrs": {"text": "@Ada"}},
                _text(" until "),
                {"type": "date", "attrs": {"timestamp": "1798588800000"}},
            ),
            {
                "type": "orderedList",
                "content": [
                    item(
                        _paragraph(_text("One")),
                        {"type": "bulletList", "content": [item(_paragraph(_text("Inner")))]},
                    ),
                    item(_paragraph(_text("Two"))),
                ],
            },
            {
                "type": "taskList",
                "content": [
                    {"type": "taskItem", "attrs": {"state": "DONE"}, "content": [_text("Ship")]}
                ],
            },
            {"type": "codeBlock", "attrs": {"language": "sql"}, "content": [_text("select 1")]},
            {
                "type": "table",
                "content": [row("tableHeader", "Plan", "Days"), row("tableCell", "A|B", "30")],
            },
            {"type": "mediaSingle", "content": [{"type": "media", "attrs": {"id": "x"}}]},
            {"type": "somethingNew", "content": [_paragraph(_text("Kept"))]},
        ],
    }

    assert to_markdown(document) == (
        "## Rules\n\n"
        "Limit is **30 days** see [plan](https://example.com/plan)\n@Ada until 2026-12-30\n\n"
        "1. One\n\n   - Inner\n2. Two\n\n"
        "- [x] Ship\n\n"
        "```sql\nselect 1\n```\n\n"
        "| Plan | Days |\n| --- | --- |\n| A\\|B | 30 |\n\n"
        "Kept"
    )


@pytest.mark.parametrize("value", [None, {}, [], {"type": "doc", "content": None}])
def test_empty_description(value: object) -> None:
    assert to_markdown(value) == ""
