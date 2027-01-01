"""Jira projects of a Tride project: one person adds them, and everybody sees in Tride only the
tickets that their own Jira account sees (D-110). Jira is simulated here."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, text, update
from sqlalchemy.orm import sessionmaker

from api.dependencies import get_jira_provider
from engine.auth.tokens import issue_jwt
from engine.config import get_settings
from engine.connectors.crypto import encrypt_text
from engine.connectors.google_drive import OAuthClientCredentials
from engine.connectors.jira import JiraBusyError, JiraProvider
from engine.models import (
    AppSetting,
    Card,
    CardConnection,
    CardReader,
    ConnectedAccount,
    File,
    Job,
    Project,
    ProjectMember,
    TicketSource,
    User,
)
from engine.services import JiraAccountService, JiraSyncService, jira_sync_service

CLIENT = "client-1"
SITE = {"id": "site-1", "name": "Example", "url": "https://example.atlassian.net"}


class Jira:
    """Tickets with the people who see them. The access token is the name of the person."""

    def __init__(self) -> None:
        self.tickets: dict[str, dict] = {}
        self.projects = {"100": ("SHOP", "Shop"), "200": ("PAY", "Payments")}
        self.members = {"100": {"ada", "ben"}, "200": {"ada"}}
        self.broken: dict[str, int] = {}
        self.renewals = 0
        self.fetched: list[str] = []

    def add(self, number: int, title: str, sees=("ada", "ben"), project="100", **fields) -> None:
        key = fields.pop("key", f"{self.projects[project][0]}-{number}")
        self.tickets[str(number)] = {
            "sees": set(sees),
            "changed": datetime.now(timezone.utc),
            "project": project,
            "issue": {
                "id": str(number),
                "key": key,
                "fields": {
                    "summary": title,
                    "status": {"name": "To Do", "statusCategory": {"key": "new"}},
                    "issuetype": {"name": "Task"},
                    "project": {"id": project},
                    "updated": datetime.now(timezone.utc).isoformat(),
                    **fields,
                },
            },
        }

    def change(self, number: int, **fields) -> None:
        ticket = self.tickets[str(number)]
        ticket["issue"]["fields"].update(fields)
        ticket["changed"] = datetime.now(timezone.utc)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth/token":
            self.renewals += 1
            sent = json.loads(request.content)["refresh_token"]
            person, _, number = sent.partition(":")
            token = {"refresh_token": f"{person}:{int(number) + 1}", "access_token": person}
            return httpx.Response(200, json={**token, "expires_in": 3600})
        person = request.headers["Authorization"].removeprefix("Bearer ")
        if person in self.broken:
            return httpx.Response(self.broken[person])
        path = path.removeprefix("/ex/jira/site-1/rest/api/3/")
        mine = {i: t for i, t in self.tickets.items() if self._sees(person, t)}
        if path == "project/search":
            found = [self._project(p) for p in self.projects if person in self.members[p]]
            return httpx.Response(200, json={"values": found, "isLast": True})
        if path.startswith("project/"):
            project = path.split("/")[1]
            if person not in self.members.get(project, ()):
                return httpx.Response(404)
            return httpx.Response(200, json=self._project(project))
        body = json.loads(request.content)
        if path == "issue/bulkfetch":
            assert len(body["issueIdsOrKeys"]) <= 100
            self.fetched += body["issueIdsOrKeys"]
            wanted = [mine[i]["issue"] for i in body["issueIdsOrKeys"] if i in mine]
            return httpx.Response(200, json={"issues": wanted, "issueErrors": []})
        assert path == "search/jql"
        project = re.match(r"project = (\d+)", body["jql"])[1]
        if person not in self.members[project]:
            return httpx.Response(400)
        found = [t for t in mine.values() if t["project"] == project]
        if window := re.search(r'updated >= "-(\d+)m"', body["jql"]):
            since = datetime.now(timezone.utc) - timedelta(minutes=int(window[1]))
            found = [t for t in found if t["changed"] >= since]
        return httpx.Response(200, json={"issues": [t["issue"] for t in found], "isLast": True})

    def _sees(self, person: str, ticket: dict) -> bool:
        return person in ticket["sees"] and person in self.members[ticket["project"]]

    def _project(self, project: str) -> dict:
        key, name = self.projects[project]
        return {"id": project, "key": key, "name": name}


class World:
    def __init__(self, sessions, app, jira: Jira) -> None:
        self.sessions, self.app, self.jira = sessions, app, jira
        self.provider = JiraProvider(
            httpx.Client(transport=httpx.MockTransport(jira)),
            oauth_client=lambda: OAuthClientCredentials(CLIENT, "secret"),
        )
        with sessions() as session:
            people = {
                n: User(id=uuid4(), email=f"{n}-{uuid4().hex[:8]}@example.com", name=n)
                for n in ("ada", "ben", "cleo")
            }
            session.add_all(people.values())
            session.flush()
            project = Project(name="P", slug=uuid4().hex, created_by_user_id=people["cleo"].id)
            session.add(project)
            session.flush()
            for name, user in people.items():
                role = "owner" if name == "cleo" else "member"
                session.add(ProjectMember(project_id=project.id, user_id=user.id, role=role))
            session.commit()
            self.project = project.id
            self.people = {name: user.id for name, user in people.items()}
        self.url = f"/v1/projects/{self.project}/jira"

    def connect(self, person: str, *, expires_in: int = 3600, account: str | None = None) -> None:
        credentials = {
            "access_token": person,
            "refresh_token": f"{person}:1",
            "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).timestamp(),
        }
        with self.sessions() as session:
            session.add(
                ConnectedAccount(
                    user_id=self.people[person],
                    provider="jira",
                    client_id=CLIENT,
                    external_id=account or f"account-{person}",
                    name=person,
                    sites=[SITE],
                    encrypted_credentials=encrypt_text(json.dumps(credentials)),
                )
            )
            session.commit()

    def client(self, person: str) -> TestClient:
        client = TestClient(self.app)
        client.cookies.set(get_settings().jwt_cookie_name, issue_jwt(self.people[person]))
        return client

    def add(self, person: str, *projects: str) -> httpx.Response:
        chosen = [{"site_id": "site-1", "id": p} for p in projects or ("100",)]
        return self.client(person).post(f"{self.url}/sources", json={"projects": chosen})

    def sources(self, person: str) -> dict:
        return self.client(person).get(self.url).json()

    def source_id(self) -> UUID:
        with self.sessions() as session:
            return session.scalar(
                select(TicketSource.id).where(TicketSource.project_id == self.project)
            )

    def sync(self, *args) -> None:
        with self.sessions() as session:
            JiraSyncService(session, provider=self.provider).sync(self.source_id(), *args)

    def titles(self, person: str) -> list[str]:
        response = self.client(person).get(f"{self.url}/sources/{self.source_id()}/tickets")
        if response.status_code == 404:
            return []
        return sorted(ticket["title"] for ticket in response.json())

    def jobs(self) -> list[dict]:
        with self.sessions() as session:
            jobs = session.scalars(
                select(Job.payload)
                .where(Job.task == "jira_source_sync_job")
                .order_by(Job.created_at)
            )
            mine = str(self.source_id())
            return [payload for payload in jobs if payload["source_id"] == mine]

    def cards(self) -> int:
        with self.sessions() as session:
            return session.scalar(
                select(func.count()).select_from(Card).where(Card.project_id == self.project)
            )


@pytest.fixture
def world(database_url, monkeypatch):
    from engine import db

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CONNECTOR_TOKEN_SECRET", "test-key")
    monkeypatch.setenv("QUEUE_BACKEND", "postgres")
    get_settings.cache_clear()
    engine = create_engine(database_url)
    sessions = sessionmaker(engine, expire_on_commit=False)
    from api.main import create_app

    app = create_app()

    def session():
        from engine.readers import NOBODY, read_as

        with sessions() as opened:
            read_as(opened, NOBODY)
            yield opened

    app.dependency_overrides[db.get_session] = session
    with sessions() as opened:
        opened.merge(
            AppSetting(
                app="jira",
                enabled=True,
                client_id=CLIENT,
                encrypted_client_secret=encrypt_text("secret"),
            )
        )
        opened.query(Job).delete()
        opened.commit()
    world = World(sessions, app, Jira())
    app.dependency_overrides[get_jira_provider] = lambda: world.provider
    yield world
    # The other tests share this database.
    with sessions() as opened:
        opened.query(Job).delete()
        opened.query(AppSetting).delete()
        opened.commit()
    engine.dispose()
    get_settings.cache_clear()


def test_everybody_sees_only_what_their_own_account_sees(world) -> None:
    world.jira.add(1, "Open checkout")
    world.jira.add(2, "Secret salaries", sees=("ada",))
    world.connect("ada")
    assert world.add("ada").status_code == 204
    world.sync()

    assert world.titles("ada") == ["SHOP-1 Open checkout", "SHOP-2 Secret salaries"]
    # Ben has not connected an account, and learns only that the project uses Jira.
    before = world.client("ben").get(world.url)
    assert before.json() == {"is_on": True, "needs_account": True, "sources": []}
    assert world.titles("ben") == []

    world.connect("ben")
    world.sync()
    [source] = world.sources("ben")["sources"]
    assert (source["key"], source["ticket_count"], source["can_remove"]) == ("SHOP", 1, False)
    assert world.titles("ben") == ["SHOP-1 Open checkout"]
    # Each ticket was read once.
    assert sorted(world.jira.fetched) == ["1", "2"]


def test_a_member_learns_nothing_about_a_project_that_jira_hides(world) -> None:
    world.jira.add(7, "Refunds", sees=("ada",), project="200")
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada", "200")
    world.sync()
    ben = world.client("ben")
    assert world.sources("ben") == {"is_on": True, "needs_account": False, "sources": []}
    [shop] = ben.get(f"{world.url}/projects").json()
    assert (shop["key"], shop["is_added"]) == ("SHOP", False)
    url = f"{world.url}/sources/{world.source_id()}"
    unknown = f"{world.url}/sources/{uuid4()}"
    for method, path in (("GET", "/tickets"), ("POST", "/sync"), ("DELETE", "")):
        hidden, missing = ben.request(method, url + path), ben.request(method, unknown + path)
        assert (hidden.status_code, hidden.text) == (missing.status_code, missing.text)
        assert hidden.status_code == 404
    assert world.add("ben", "200").status_code == 404


def test_a_project_is_added_once(world) -> None:
    world.jira.add(1, "One")
    for person in ("ada", "ben"):
        world.connect(person)
        assert world.add(person).status_code == 204
    with world.sessions() as session:
        [source] = session.scalars(
            select(TicketSource).where(TicketSource.project_id == world.project)
        )
        assert source.added_by_user_id == world.people["ada"]
    assert len(world.jobs()) == 1


def test_changes_moves_and_lost_access_arrive(world) -> None:
    for number in (1, 2, 3, 4):
        world.jira.add(number, f"T{number}")
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()
    assert len(world.titles("ben")) == 4

    world.jira.change(1, summary="New title", status={"name": "Done"})
    del world.jira.tickets["2"]
    world.jira.tickets["3"]["project"] = "200"
    world.jira.tickets["4"]["sees"] = {"ada"}
    world.sync()
    assert world.titles("ada") == ["SHOP-1 New title", "SHOP-4 T4"]
    assert world.titles("ben") == ["SHOP-1 New title"]
    assert world.cards() == 2

    # Ben leaves the Jira project.
    world.jira.members["100"] = {"ada"}
    world.sync()
    assert world.titles("ben") == []
    assert len(world.titles("ada")) == 2


def test_only_one_account_failing_changes_nothing_for_the_others(world) -> None:
    world.jira.add(1, "Both")
    world.jira.add(2, "Only Ben", sees=("ben",))
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()
    world.jira.broken["ben"] = 500
    world.jira.add(3, "Later")
    world.sync()
    # What Ben saw stays until it is not confirmed for 7 days.
    assert world.titles("ben") == ["SHOP-1 Both", "SHOP-2 Only Ben"]
    assert world.titles("ada") == ["SHOP-1 Both", "SHOP-3 Later"]
    with world.sessions() as session:
        old = datetime.now(timezone.utc) - timedelta(days=8)
        session.execute(
            update(CardReader)
            .where(CardReader.user_id == world.people["ben"])
            .values(checked_at=old)
        )
        session.commit()
    assert world.titles("ben") == []
    world.sync()
    assert world.cards() == 2


def test_the_end_of_an_account_is_shown_and_all_failing_is_an_error(world) -> None:
    world.jira.add(1, "One")
    world.connect("ada")
    world.add("ada")
    world.sync()
    world.jira.broken["ada"] = 500
    with pytest.raises(Exception, match="500"):
        world.sync()
    [source] = world.sources("ada")["sources"]
    assert (source["status"], source["last_error"]) == (
        "error",
        "The last sync failed. Tride tries again.",
    )
    world.jira.broken["ada"] = 401
    world.sync()
    overview = world.sources("ada")
    assert overview["needs_account"] is True
    assert "Jira account" in overview["sources"][0]["last_error"]
    assert world.client("ada").get(f"{world.url}/projects").status_code == 409


def test_an_account_that_cannot_be_read_does_not_stop_the_others(world) -> None:
    world.jira.add(1, "One")
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    with world.sessions() as session:
        session.execute(
            update(ConnectedAccount)
            .where(ConnectedAccount.user_id == world.people["ben"])
            .values(encrypted_credentials="saved with another key")
        )
        session.commit()
    world.sync()
    assert world.titles("ada") == ["SHOP-1 One"]
    assert world.client("ben").get("/v1/connectors/jira").json()["status"] == "error"


def test_a_check_writes_only_what_changed(world) -> None:
    for number, title in ((1, "One"), (2, "Two"), (3, "Three")):
        world.jira.add(number, title)
    world.connect("ada")
    world.add("ada")
    world.sync()

    def saved() -> dict:
        with world.sessions() as session:
            rows = session.execute(
                select(Card.title, CardReader.checked_at)
                .join(Card, Card.id == CardReader.card_id)
                .where(Card.project_id == world.project)
            )
            return dict(rows.tuples().all())

    first = saved()
    old = datetime.now(timezone.utc) - timedelta(days=2)
    with world.sessions() as session:
        two = select(Card.id).where(Card.project_id == world.project, Card.title.contains("Two"))
        session.execute(
            update(CardReader).where(CardReader.card_id.in_(two)).values(checked_at=old)
        )
        session.commit()
    world.jira.tickets["3"]["sees"] = set()
    world.jira.add(4, "Four")
    world.sync()
    second = saved()
    one, two, three, four = (
        next(t for t in {**first, **second} if name in t)
        for name in ("One", "Two", "Three", "Four")
    )
    assert set(second) == {one, two, four}
    assert second[one] == first[one]
    assert second[two] > first[two]


def test_a_very_large_project_can_be_checked(world) -> None:
    """PostgreSQL takes at most 65,535 values in one statement."""
    world.connect("ada")
    world.add("ada")
    number = 66_000
    with world.sessions() as session:
        session.execute(
            text(
                "INSERT INTO cards (id, project_id, source, external_id, kind, title, summary, "
                "ticket_source_id, format_version) SELECT gen_random_uuid(), :project, 'jira', "
                "'site-1:' || n, 'ticket', 'T', '', :source, 1 FROM generate_series(1, :number) n"
            ),
            {"project": world.project, "source": world.source_id(), "number": number},
        )
        session.commit()
        sync = JiraSyncService(session, provider=world.provider)
        access = JiraAccountService(session, provider=world.provider).access(world.people["ada"])
        everything = {str(n) for n in range(1, number + 1)}
        sync._save_seen(world.source_id(), world.people["ada"], access, everything)
    assert world.sources("ada")["sources"][0]["ticket_count"] == number


def test_a_renewed_token_is_saved_before_it_is_used(world) -> None:
    world.jira.add(1, "One")
    world.connect("ada", expires_in=-10)
    world.add("ada")
    world.sync()
    assert world.jira.renewals == 1
    with world.sessions() as session:
        access = JiraAccountService(session, provider=world.provider).access(world.people["ada"])
    assert access.credentials["refresh_token"] == "ada:2"


def test_disconnecting_an_account_hides_its_tickets_at_once(world) -> None:
    world.jira.add(1, "One")
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()
    assert world.client("ben").delete("/v1/connectors/jira").status_code == 204
    assert world.titles("ben") == []
    assert world.titles("ada") == ["SHOP-1 One"]


def test_an_account_that_is_disconnected_during_a_sync_gets_nothing(world) -> None:
    world.jira.add(1, "One")
    world.connect("ada")
    world.add("ada")
    ask = world.jira._project

    def disconnect_meanwhile(project):
        with world.sessions() as session:
            JiraAccountService(session, provider=world.provider).disconnect(world.people["ada"])
        return ask(project)

    world.jira._project = disconnect_meanwhile
    world.sync()
    with world.sessions() as session:
        assert not session.scalars(
            select(CardReader).where(CardReader.user_id == world.people["ada"])
        ).all()


def test_removing_a_project_deletes_its_tickets(world) -> None:
    world.jira.add(1, "One")
    world.jira.add(2, "Hidden from the one who removes it", sees=("ben",))
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()
    url = f"{world.url}/sources/{world.source_id()}"
    assert world.client("ben").delete(url).status_code == 403
    assert world.cards() == 2
    assert world.client("ada").delete(url).status_code == 204
    assert world.cards() == 0
    # A job that was still waiting does nothing.
    with world.sessions() as session:
        JiraSyncService(session, provider=world.provider).sync(uuid4())


def test_a_project_that_nobody_can_see_any_more_is_removed(world) -> None:
    world.jira.add(1, "One")
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()

    def later() -> None:
        with world.sessions() as session:
            old = CardReader.checked_at - timedelta(days=8)
            session.execute(update(CardReader).values(checked_at=old))
            session.commit()
        world.sync()

    def leave(person: str) -> None:
        with world.sessions() as session:
            member = delete(ProjectMember).where(
                ProjectMember.project_id == world.project,
                ProjectMember.user_id == world.people[person],
            )
            session.execute(member)
            session.commit()

    # Ada added it. She sees the entry and can remove it, also when Jira shows her nothing.
    world.jira.members["100"] = set()
    later()
    assert world.cards() == 0
    assert len(world.sources("ada")["sources"]) == 1

    world.jira.members["100"] = {"ada", "ben"}
    world.sync()
    leave("ada")
    # Ben still sees it.
    later()
    assert world.titles("ben") == ["SHOP-1 One"]
    # Without him it stays until his last look is 7 days old.
    world.jira.members["100"] = set()
    with world.sessions() as session:
        seen = datetime.now(timezone.utc) - timedelta(days=1)
        session.execute(update(CardReader).values(checked_at=seen))
        session.commit()
    world.jira.broken["ben"] = 401
    world.sync()
    assert world.source_id() is not None and world.cards() == 1
    later()
    assert world.source_id() is None and world.cards() == 0


def test_links_between_tickets_and_files(world) -> None:
    link = {"type": {"outward": "blocks", "inward": "is blocked by"}}
    other = {"id": "3", "key": "SHOP-3"}
    world.jira.add(
        1,
        "Checkout",
        issuelinks=[{**link, "outwardIssue": other}],
        parent={"key": "SHOP-2"},
        description={
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "See rules.md, SHOP-3"}]}
            ],
        },
    )
    world.connect("ada")
    with world.sessions() as session:
        file = File(
            project_id=world.project,
            filename="rules.md",
            mime_type="text/markdown",
            byte_size=1,
            sha256="a" * 64,
            storage_key="x",
        )
        session.add(file)
        session.flush()
        session.add(
            Card(
                project_id=world.project,
                source="tride",
                external_id="rules",
                kind="document",
                file_id=file.id,
                title="rules.md",
                summary="",
                names=["rules.md"],
                format_version=1,
            )
        )
        session.commit()
    world.add("ada")
    world.sync()
    # These come later, and the first ticket does not change.
    world.jira.add(2, "Epic")
    world.jira.add(3, "Payment", issuelinks=[{**link, "inwardIssue": {"id": "1", "key": "SHOP-1"}}])
    world.sync()
    with world.sessions() as session:
        cards = session.scalars(select(Card).where(Card.project_id == world.project))
        titles = {card.id: card.title for card in cards}
        found = {
            (titles[c.from_card_id], c.kind, titles[c.to_card_id])
            for c in session.scalars(select(CardConnection))
            if c.from_card_id in titles
        }
        [checkout] = session.scalars(
            select(Card).where(Card.project_id == world.project, Card.title == "SHOP-1 Checkout")
        )
        assert "rules.md" not in checkout.summary
    assert found == {
        ("SHOP-1 Checkout", "blocks", "SHOP-3 Payment"),
        ("SHOP-1 Checkout", "part_of", "SHOP-2 Epic"),
        ("SHOP-1 Checkout", "mentions", "rules.md"),
    }


def test_a_ticket_opens_only_for_those_who_see_it(world) -> None:
    def text(words):
        return {
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": words}]}],
        }

    comments = [
        {"id": "1", "author": {"displayName": "Ada"}, "body": text("Looks good")},
        {"id": "2", "body": text("Only for admins"), "visibility": {"type": "role"}},
    ]
    world.jira.add(
        1,
        "Open",
        description=text("See SHOP-2"),
        comment={"comments": comments, "total": 2},
        labels=["web"],
    )
    world.jira.add(2, "Secret salaries", sees=("ada",))
    for person in ("ada", "ben"):
        world.connect(person)
    world.add("ada")
    world.sync()
    with world.sessions() as session:
        cards = session.scalars(select(Card).where(Card.project_id == world.project))
        ids = {card.title.split()[0]: card.id for card in cards}
    url = f"{world.url}/tickets/"

    page = world.client("ada").get(f"{url}{ids['SHOP-1']}").json()
    assert (page["ticket"]["title"], page["labels"]) == ("SHOP-1 Open", ["web"])
    [connection] = page["connections"]
    assert (connection["kind"], connection["outgoing"]) == ("mentions", True)
    assert connection["ticket_id"] == str(ids["SHOP-2"])
    ben = world.client("ben")
    # The ticket names it in its own text, which Ben reads in Jira too. Its title stays hidden.
    assert ben.get(f"{url}{ids['SHOP-1']}").json()["connections"] == []
    answer = ben.get(f"{url}{ids['SHOP-1']}/text").json()
    assert answer["description"] == "See SHOP-2"
    assert [(c["author"], c["text"]) for c in answer["comments"]] == [("Ada", "Looks good")]
    for path in ("", "/text"):
        hidden = ben.get(f"{url}{ids['SHOP-2']}{path}")
        missing = ben.get(f"{url}{uuid4()}{path}")
        assert (hidden.status_code, hidden.text) == (missing.status_code, missing.text)
        assert hidden.status_code == 404

    # Jira took the access away after the last sync.
    world.jira.tickets["1"]["sees"] = {"ada"}
    assert ben.get(f"{url}{ids['SHOP-1']}/text").status_code == 404
    world.jira.broken["ada"] = 500
    assert world.client("ada").get(f"{url}{ids['SHOP-1']}/text").status_code == 502
    assert world.client("ada").get(f"{url}{ids['SHOP-1']}").status_code == 200


def test_a_large_project_is_read_in_several_jobs(world, monkeypatch) -> None:
    for number in range(1, 251):
        world.jira.add(number, f"T{number}")
    world.connect("ada")
    world.add("ada")
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(jira_sync_service, "_clock", lambda: next(clock))
    world.sync()
    # The part that is ready can be used already.
    [source] = world.sources("ada")["sources"]
    assert source["status"] == "syncing"
    assert 0 < source["ticket_count"] < 250
    for _ in range(5):
        payload = world.jobs()[-1]
        if (
            "round_started" not in payload
            or world.sources("ada")["sources"][0]["status"] == "active"
        ):
            break
        world.sync(datetime.fromisoformat(payload["round_started"]))
    [source] = world.sources("ada")["sources"]
    assert (source["status"], source["ticket_count"]) == ("active", 250)
    assert len(world.jira.fetched) == len(set(world.jira.fetched)) == 250
    pages = [
        world.client("ada")
        .get(f"{world.url}/sources/{world.source_id()}/tickets?limit=100&offset={offset}")
        .json()
        for offset in (0, 100, 200)
    ]
    assert [len(page) for page in pages] == [100, 100, 50]
    assert len({ticket["id"] for page in pages for ticket in page}) == 250


def test_two_workers_do_not_read_one_project_together(world) -> None:
    world.jira.add(1, "One")
    world.connect("ada")
    world.add("ada")
    ask = world.jira._project
    nested = []

    def second_worker(project):
        if not nested:
            nested.append(1)
            world.sync()
            assert world.cards() == 0
        return ask(project)

    world.jira._project = second_worker
    world.sync()
    assert world.titles("ada") == ["SHOP-1 One"]
    # The first worker starts the round that the second one wanted.
    assert len(world.jobs()) == 2


def test_a_busy_jira_is_tried_again_and_jira_off_reads_nothing(world) -> None:
    world.jira.add(1, "One")
    world.connect("ada")
    world.add("ada")
    world.jira.broken["ada"] = 429
    with pytest.raises(JiraBusyError):
        world.sync()
    assert world.sources("ada")["sources"][0]["status"] == "syncing"
    world.jira.broken.clear()
    with world.sessions() as session:
        session.get(AppSetting, "jira").enabled = False
        session.commit()
    world.sync()
    assert world.cards() == 0
    assert world.sources("ada")["is_on"] is False
    assert world.add("ada").status_code == 409


def test_due_projects_are_queued_once(world) -> None:
    world.connect("ada")
    world.add("ada")
    for _ in range(2):
        with world.sessions() as session:
            JiraSyncService(session, provider=world.provider).enqueue_due()
    assert len(world.jobs()) == 2


def test_every_look_for_due_sources_finds_this_one(world) -> None:
    world.jira.add(1, "Open")
    world.connect("ada")
    world.add("ada")
    world.sync()
    with world.sessions() as session:
        source = session.get(TicketSource, world.source_id())
        # Due sources are looked for every 5 minutes, so this is about every half an hour.
        assert source.next_sync_at < source.last_sync_at + timedelta(minutes=29)
