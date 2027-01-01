"""Jira Cloud, read only. Every person signs in with their own Atlassian account."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from engine.config import get_settings
from engine.connectors.google_drive import OAuthClientCredentials
from engine.connectors.jira_text import to_markdown

JIRA_PROVIDER = "jira"
JIRA_SCOPES = ("read:jira-work", "read:jira-user", "offline_access")

_AUTH_URL = "https://auth.atlassian.com/authorize"
_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
_API_URL = "https://api.atlassian.com"
_SITE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
_PROJECT_ID = re.compile(r"[0-9]{1,20}")
_PROJECTS_PER_PAGE = 50
TICKETS_PER_REQUEST = 100
# Jira allows larger pages when only ids are asked for.
_IDS_PER_PAGE = 5000
_TICKET_FIELDS = (
    "summary",
    "description",
    "issuetype",
    "status",
    "priority",
    "assignee",
    "labels",
    "project",
    "parent",
    "issuelinks",
    "comment",
    "created",
    "updated",
    "duedate",
)


class JiraConfigurationError(RuntimeError):
    pass


class JiraAPIError(RuntimeError):
    pass


class JiraNotFoundError(JiraAPIError):
    pass


class JiraAccessEndedError(JiraAPIError):
    """Atlassian no longer accepts the saved access. Only a new sign-in helps."""

    def __init__(self) -> None:
        super().__init__("Jira no longer accepts this connection. Connect your account again.")


class JiraBusyError(JiraAPIError):
    """Too many requests. `retry_after` is in seconds, when Jira names a time."""

    def __init__(self, retry_after: int | None) -> None:
        super().__init__("Jira received too many requests. Tride tries again later.")
        self.retry_after = retry_after


@dataclass(frozen=True)
class JiraSite:
    id: str
    name: str
    url: str


@dataclass(frozen=True)
class JiraAccount:
    id: str
    name: str


@dataclass(frozen=True)
class JiraProject:
    id: str
    key: str
    name: str


@dataclass(frozen=True)
class JiraLink:
    """`words` reads from this ticket to the other one, for example "blocks". The title of
    the other ticket is left out, because its readers can differ."""

    words: str
    ticket_id: str
    ticket_key: str


@dataclass(frozen=True)
class JiraComment:
    id: str
    author: str
    text: str
    created_at: datetime | None


@dataclass(frozen=True)
class JiraTicket:
    id: str
    key: str
    project_id: str
    title: str
    description: str
    kind: str
    status: str
    is_done: bool
    priority: str
    assignee_id: str
    assignee: str
    labels: tuple[str, ...]
    parent_key: str | None
    links: tuple[JiraLink, ...]
    comments: tuple[JiraComment, ...]
    # Jira sends only some comments of a long discussion with a search.
    has_more_comments: bool
    created_at: datetime | None
    updated_at: datetime | None
    due_on: str | None


def jira_redirect_uri() -> str:
    return f"{get_settings().web_base_url.rstrip('/')}/v1/connectors/jira/callback"


class JiraProvider:
    """`oauth_client` is asked again each time, so a change by an admin applies right away.

    Atlassian replaces the refresh token at every renewal and refuses the old one soon
    after. Call `fresh_credentials` first and save what it returns before using it."""

    provider = JIRA_PROVIDER
    scopes = JIRA_SCOPES

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        oauth_client: Callable[[], OAuthClientCredentials],
    ) -> None:
        self._client = client or httpx.Client(timeout=30, headers={"User-Agent": "Tride"})
        self._oauth_client = oauth_client

    def authorization_url(self, *, state: str) -> str:
        query = urlencode(
            {
                "audience": "api.atlassian.com",
                "client_id": self._oauth_client().client_id,
                "scope": " ".join(self.scopes),
                "redirect_uri": jira_redirect_uri(),
                "state": state,
                "response_type": "code",
                "prompt": "consent",
            }
        )
        return f"{_AUTH_URL}?{query}"

    def exchange_code(self, code: str) -> dict[str, Any]:
        return self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": jira_redirect_uri(),
            },
            "finish the Jira sign-in",
        )

    def fresh_credentials(self, credentials: dict[str, Any]) -> dict[str, Any]:
        """The same object when it is still valid."""
        expires_at = credentials.get("expires_at")
        soon = datetime.now(timezone.utc) + timedelta(minutes=2)
        if expires_at and float(expires_at) > soon.timestamp():
            return credentials
        refresh_token = credentials.get("refresh_token")
        if not refresh_token:
            raise JiraAccessEndedError()
        renewed = self._token(
            {"grant_type": "refresh_token", "refresh_token": refresh_token},
            "renew the Jira sign-in",
        )
        return {**credentials, **renewed}

    def list_sites(self, credentials: dict[str, Any]) -> list[JiraSite]:
        """The sites that the person allowed, without those that are not Jira."""
        payload = self._send("GET", f"{_API_URL}/oauth/token/accessible-resources", credentials)
        if not isinstance(payload, list):
            raise JiraAPIError("Jira sent an unexpected list of sites.")
        return [
            JiraSite(id=str(site["id"]), name=str(site.get("name") or ""), url=str(site["url"]))
            for site in payload
            if "read:jira-work" in (site.get("scopes") or [])
        ]

    def account(self, credentials: dict[str, Any], site_id: str) -> JiraAccount:
        payload = self._api("GET", credentials, site_id, "myself")
        return JiraAccount(id=str(payload["accountId"]), name=str(payload.get("displayName") or ""))

    def list_projects(self, credentials: dict[str, Any], site_id: str) -> list[JiraProject]:
        projects: list[JiraProject] = []
        while True:
            page = self._api(
                "GET",
                credentials,
                site_id,
                "project/search",
                params={
                    "startAt": len(projects),
                    "maxResults": _PROJECTS_PER_PAGE,
                    "orderBy": "name",
                    "action": "browse",
                },
            )
            values = page.get("values") or []
            projects += [
                JiraProject(id=str(item["id"]), key=str(item["key"]), name=str(item["name"]))
                for item in values
            ]
            if page.get("isLast", True) or not values:
                return projects

    def project(
        self, credentials: dict[str, Any], site_id: str, project_id: str
    ) -> JiraProject | None:
        """None when this person cannot open it, or it is gone. A search would answer both with
        an error that looks like any other mistake."""
        path = f"project/{_checked(_PROJECT_ID, project_id)}"
        try:
            item = self._api("GET", credentials, site_id, path)
        except JiraNotFoundError:
            return None
        return JiraProject(id=str(item["id"]), key=str(item["key"]), name=str(item["name"]))

    def tickets_by_id(
        self, credentials: dict[str, Any], site_id: str, ticket_ids: list[str]
    ) -> list[JiraTicket]:
        """At most `TICKETS_PER_REQUEST`. Those that the person cannot see are left out."""
        body = {"issueIdsOrKeys": ticket_ids, "fields": list(_TICKET_FIELDS)}
        page = self._api("POST", credentials, site_id, "issue/bulkfetch", json=body)
        if "issues" not in page:
            raise JiraAPIError("Jira sent an answer without tickets.")
        return [_ticket(issue) for issue in page["issues"]]

    def tickets(
        self,
        credentials: dict[str, Any],
        site_id: str,
        project_id: str,
        *,
        changed_within: timedelta | None = None,
    ) -> Iterator[JiraTicket]:
        """Only tickets that the person can see. With `changed_within`, only recent changes.
        A length of time does not depend on the time zone of the account, a date does."""
        jql = f"project = {_checked(_PROJECT_ID, project_id)}"
        if changed_within is not None:
            minutes = max(1, -(-int(changed_within.total_seconds()) // 60))
            jql += f' AND updated >= "-{minutes}m"'
        for issue in self._search(credentials, site_id, jql, _TICKET_FIELDS, TICKETS_PER_REQUEST):
            yield _ticket(issue)

    def visible_ticket_ids(
        self, credentials: dict[str, Any], site_id: str, project_id: str
    ) -> set[str]:
        """Every ticket of the project that this person can see, also with security levels."""
        jql = f"project = {_checked(_PROJECT_ID, project_id)}"
        found = self._search(credentials, site_id, jql, ("id",), _IDS_PER_PAGE)
        return {str(issue["id"]) for issue in found}

    def _search(
        self,
        credentials: dict[str, Any],
        site_id: str,
        jql: str,
        fields: tuple[str, ...],
        page_size: int,
    ) -> Iterator[dict[str, Any]]:
        body: dict[str, Any] = {
            # The key does not change while the pages are read.
            "jql": f"{jql} ORDER BY key ASC",
            "fields": list(fields),
            "maxResults": page_size,
        }
        while True:
            page = self._api("POST", credentials, site_id, "search/jql", json=body)
            if "issues" not in page:
                raise JiraAPIError("Jira sent a search result without tickets.")
            yield from page["issues"]
            token = page.get("nextPageToken")
            if not token:
                # A list that ends too early would look like deleted tickets.
                if page.get("isLast") is False:
                    raise JiraAPIError("Jira ended the list of tickets too early.")
                return
            if token == body.get("nextPageToken"):
                raise JiraAPIError("Jira sent the same page of tickets twice.")
            body["nextPageToken"] = token

    def _api(
        self, method: str, credentials: dict[str, Any], site_id: str, path: str, **request: Any
    ) -> dict[str, Any]:
        url = f"{_API_URL}/ex/jira/{_checked(_SITE_ID, site_id)}/rest/api/3/{path}"
        payload = self._send(method, url, credentials, **request)
        if not isinstance(payload, dict):
            raise JiraAPIError("Jira sent an unexpected answer.")
        return payload

    def _send(self, method: str, url: str, credentials: dict[str, Any], **request: Any) -> Any:
        response = self._client.request(
            method,
            url,
            headers={
                "Authorization": f"Bearer {credentials['access_token']}",
                "Accept": "application/json",
            },
            **request,
        )
        if response.status_code == 401:
            raise JiraAccessEndedError()
        return _json(response, "read from Jira")

    def _token(self, grant: dict[str, str], action: str) -> dict[str, Any]:
        oauth_client = self._oauth_client()
        response = self._client.post(
            _TOKEN_URL,
            json={
                **grant,
                "client_id": oauth_client.client_id,
                "client_secret": oauth_client.client_secret,
            },
        )
        # Atlassian documents the first one and also sends the second.
        is_refused = "invalid_grant" in response.text or "token is invalid" in response.text
        if response.status_code in (400, 401, 403) and is_refused:
            raise JiraAccessEndedError()
        data = _json(response, action)
        if not isinstance(data, dict) or not data.get("access_token"):
            raise JiraAPIError(f"Could not {action}. Jira sent an unexpected answer.")
        expires = datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in") or 0))
        return {**data, "expires_at": expires.timestamp()}


def _json(response: httpx.Response, action: str) -> Any:
    """Errors never repeat Jira's answer, which can contain ticket text."""
    if response.status_code == 429:
        wait = response.headers.get("Retry-After", "")
        raise JiraBusyError(int(wait) if wait.isdigit() else None)
    if response.status_code == 404:
        raise JiraNotFoundError(f"Could not {action}. Jira answered 404.")
    if response.status_code != 200:
        raise JiraAPIError(f"Could not {action}. Jira answered {response.status_code}.")
    try:
        return response.json()
    except ValueError as error:
        raise JiraAPIError(f"Could not {action}. Jira sent an unexpected answer.") from error


def _checked(pattern: re.Pattern[str], value: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError("invalid Jira id")
    return value


def _ticket(issue: dict[str, Any]) -> JiraTicket:
    fields = issue.get("fields") or {}
    status = fields.get("status") or {}
    comments = fields.get("comment") or {}
    received = comments.get("comments") or []
    return JiraTicket(
        id=str(issue["id"]),
        key=str(issue["key"]),
        project_id=str((fields.get("project") or {}).get("id") or ""),
        title=str(fields.get("summary") or ""),
        description=to_markdown(fields.get("description")),
        kind=_name(fields.get("issuetype")),
        status=_name(status),
        is_done=(status.get("statusCategory") or {}).get("key") == "done",
        priority=_name(fields.get("priority")),
        assignee_id=str((fields.get("assignee") or {}).get("accountId") or ""),
        assignee=str((fields.get("assignee") or {}).get("displayName") or ""),
        labels=tuple(str(label) for label in fields.get("labels") or []),
        parent_key=(fields.get("parent") or {}).get("key"),
        links=tuple(_links(fields.get("issuelinks") or [])),
        comments=tuple(
            JiraComment(
                id=str(comment["id"]),
                author=str((comment.get("author") or {}).get("displayName") or ""),
                text=to_markdown(comment.get("body")),
                created_at=_moment(comment.get("created")),
            )
            for comment in received
            if _is_open_comment(comment)
        ),
        has_more_comments=int(comments.get("total") or 0) > len(received),
        created_at=_moment(fields.get("created")),
        updated_at=_moment(fields.get("updated")),
        due_on=fields.get("duedate"),
    )


def _is_open_comment(comment: dict[str, Any]) -> bool:
    """Not limited to a role or group, and not an internal note of a service desk. Those
    have other readers than the ticket."""
    return not comment.get("visibility") and comment.get("jsdPublic") is not False


def _links(links: list[dict[str, Any]]) -> Iterator[JiraLink]:
    for link in links:
        kind = link.get("type") or {}
        for side, words in (("outwardIssue", "outward"), ("inwardIssue", "inward")):
            if other := link.get(side):
                yield JiraLink(
                    words=str(kind.get(words) or kind.get("name") or ""),
                    ticket_id=str(other["id"]),
                    ticket_key=str(other["key"]),
                )


def _name(value: dict[str, Any] | None) -> str:
    return str((value or {}).get("name") or "")


def _moment(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
