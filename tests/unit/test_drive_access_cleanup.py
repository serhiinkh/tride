"""Tride's access at Google ends once no source uses that Google account: when a
source is disconnected, a project is deleted or a member leaves. Revoking ends the
whole grant, so it waits while any other source still relies on it."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from api.services.project_service import ProjectService
from engine.connectors.crypto import decrypt_text, encrypt_text
from engine.connectors.google_drive import GoogleDriveProvider
from engine.models import (
    ConnectedSource,
    ConnectedSourceItem,
    File,
    Folder,
    GroupConnection,
    OAuthClient,
    Project,
    ProjectChange,
    ProjectMember,
    SuggestedUpdate,
    User,
)
from engine.repositories.connected_source_repository import OWNER_LEFT_REASON, PAUSED_STATUS
from engine.services import (
    Actor,
    ConnectedSourceDisconnectForbiddenError,
    ConnectedSourceNotFoundError,
    ConnectedSourceOwnerRemovedError,
    ConnectedSourceReconnectError,
    ConnectedSourceService,
    ConnectorAccessService,
    can_reconnect,
)

pytestmark = pytest.mark.usefixtures("google_drive_on")


@compiles(JSONB, "sqlite")
def _jsonb_as_json(element, compiler, **kw) -> str:
    return "JSON"


class FakeGoogle:
    """Tokens look like `account:number`. Revoking one ends the whole account."""

    def __init__(self) -> None:
        self.revoked: list[str] = []
        self.revoke_result: bool | Exception = True
        self.identifies = True
        self.opens_folder = True
        self.during_listing = lambda: None

    def account_email(self, credentials: dict) -> str:
        return f"{self.account_id(credentials)}@example.com"

    def account_id(self, credentials: dict) -> str:
        if not self.identifies:
            raise RuntimeError("google down")
        return credentials["refresh_token"].split(":")[0]

    def can_open_folder(self, *, credentials: dict, folder_id: str) -> bool:
        return self.opens_folder

    def revoke(self, credentials: dict) -> bool:
        self.revoked.append(credentials["refresh_token"])
        if isinstance(self.revoke_result, Exception):
            raise self.revoke_result
        return self.revoke_result

    def list_items(self, *, credentials: dict, root_external_id: str):
        self.during_listing()
        return credentials, [], []


@pytest.fixture
def env():
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    for model in (
        User, Project, ProjectMember, OAuthClient, Folder, File, SuggestedUpdate,
        ProjectChange, ConnectedSource, ConnectedSourceItem, GroupConnection,
    ):  # fmt: skip
        model.__table__.create(engine)
    google = FakeGoogle()
    providers = {"google_drive": google}
    with Session(engine) as session:
        users = [User(id=uuid4(), email=f"{name}@example.com") for name in ("alex", "sam")]
        session.add_all(users)
        session.flush()
        alex, sam = (user.id for user in users)
        projects = [
            Project(id=uuid4(), name=slug, slug=slug, created_by_user_id=alex)
            for slug in ("one", "two")
        ]
        session.add_all(projects)
        session.flush()
        one, two = (project.id for project in projects)
        for project_id in (one, two):
            session.add(ProjectMember(project_id=project_id, user_id=alex, role="owner"))
            session.add(ProjectMember(project_id=project_id, user_id=sam, role="member"))
        session.commit()

        access = ConnectorAccessService(session, providers=providers)
        project_service = ProjectService(session)
        project_service._connector_access = access
        project_service._queue = SimpleNamespace(enqueue=lambda name, payload: None)
        project_service._oauth_tokens = SimpleNamespace(revoke_for_member=lambda **kwargs: 0)
        source_service = ConnectedSourceService(session, providers=providers)
        queued: list[dict] = []
        source_service._queue = SimpleNamespace(
            enqueue=lambda name, payload: queued.append(payload)
        )

        def connect(project_id: UUID, user_id: UUID, token: str, *, known=True, **values) -> UUID:
            source = ConnectedSource(
                project_id=project_id,
                owner_user_id=user_id,
                provider="google_drive",
                display_name="Plans",
                root_external_id="folder",
                encrypted_credentials=encrypt_text(json.dumps({"refresh_token": token})),
                provider_metadata={"account_id": token.split(":")[0]} if known else {},
                **values,
            )
            session.add(source)
            session.commit()
            return source.id

        yield SimpleNamespace(
            session=session,
            google=google,
            alex=alex,
            sam=sam,
            one=one,
            two=two,
            connect=connect,
            queued=queued,
            projects=project_service,
            sources=source_service,
            source=lambda source_id: session.get(ConnectedSource, source_id),
            disconnect=lambda project_id, source_id: source_service.disconnect(
                project_id, source_id, actor=Actor.web(alex), is_project_owner=True
            ),
        )
    engine.dispose()


def test_last_source_revokes_access(env) -> None:
    first = env.connect(env.one, env.sam, "work:1")
    second = env.connect(env.two, env.sam, "work:2")

    env.disconnect(env.one, first)
    assert env.google.revoked == []

    env.disconnect(env.two, second)
    assert env.google.revoked == ["work:2"]


@pytest.mark.parametrize(("groups_account", "revoked"), [("work", []), ("home", ["work:1"])])
def test_access_that_also_reads_groups_is_kept(env, groups_account, revoked) -> None:
    source = env.connect(env.one, env.sam, "work:1")
    env.session.add(
        GroupConnection(
            provider="google",
            account_email=f"{groups_account}@example.com",
            encrypted_credentials="x",
        )
    )
    env.session.commit()

    env.disconnect(env.one, source)

    assert env.google.revoked == revoked


def test_each_google_account_is_revoked_on_its_own(env) -> None:
    work = env.connect(env.one, env.sam, "work:1")
    env.connect(env.one, env.sam, "home:1")

    env.disconnect(env.one, work)

    assert env.google.revoked == ["work:1"]


def test_a_colleague_with_the_same_google_account_keeps_access(env) -> None:
    source = env.connect(env.one, env.sam, "shared:1")
    env.connect(env.two, env.alex, "shared:2")

    env.disconnect(env.one, source)

    assert env.google.revoked == []


def test_deleting_a_project_revokes_only_unused_accounts(env) -> None:
    # Folders connected together share one token.
    env.connect(env.one, env.sam, "work:1")
    env.connect(env.one, env.sam, "work:1")
    env.connect(env.one, env.alex, "home:1")
    env.connect(env.two, env.alex, "home:2")

    env.projects.delete(env.one)

    assert env.google.revoked == ["work:1"]
    assert env.session.query(ConnectedSource).count() == 1


def test_leaving_a_project_forgets_and_revokes_access(env) -> None:
    source = env.connect(env.one, env.sam, "work:1")
    other = env.connect(env.one, env.alex, "home:1")

    env.projects.remove_member(project_id=env.one, user_id=env.sam)

    row = env.source(source)
    assert (row.status, row.last_error) == (PAUSED_STATUS, OWNER_LEFT_REASON)
    assert (row.encrypted_credentials, row.credential_metadata) == (None, {})
    assert env.source(other).encrypted_credentials is not None
    assert env.google.revoked == ["work:1"]


def test_leaving_one_project_keeps_access_used_in_another(env) -> None:
    source = env.connect(env.one, env.sam, "work:1")
    still_used = env.connect(env.two, env.sam, "work:2")

    env.projects.remove_member(project_id=env.one, user_id=env.sam)
    assert env.source(source).encrypted_credentials is None
    assert env.google.revoked == []

    # The paused source no longer counts as using the account.
    env.disconnect(env.two, still_used)
    assert env.google.revoked == ["work:2"]


def test_rejoining_needs_a_new_connection(env) -> None:
    source = env.connect(env.one, env.sam, "work:1")
    env.projects.remove_member(project_id=env.one, user_id=env.sam)
    env.session.add(ProjectMember(project_id=env.one, user_id=env.sam, role="member"))
    env.session.commit()

    with pytest.raises(ConnectedSourceOwnerRemovedError):
        env.sources.enqueue_sync(env.one, source)


def test_a_running_sync_cannot_store_access_again(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status="active")
    env.google.during_listing = lambda: env.projects.remove_member(
        project_id=env.one, user_id=env.sam
    )

    with pytest.raises(ConnectedSourceNotFoundError):
        env.sources.sync_source(source)

    env.session.expire_all()
    row = env.source(source)
    assert (row.status, row.encrypted_credentials) == (PAUSED_STATUS, None)


def test_a_sync_that_fails_because_its_person_left_stays_paused(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status="active")

    def leave_and_fail() -> None:
        env.projects.remove_member(project_id=env.one, user_id=env.sam)
        raise RuntimeError("invalid_grant")

    env.google.during_listing = leave_and_fail

    env.sources.sync_source(source)

    row = env.source(source)
    assert (row.status, row.last_error) == (PAUSED_STATUS, OWNER_LEFT_REASON)


def test_sync_learns_the_account_of_older_sources(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", known=False)

    env.sources.sync_source(source)

    assert env.source(source).provider_metadata == {"account_id": "work"}


def test_connecting_remembers_the_account_even_if_google_does_not_answer(env) -> None:
    def create() -> dict:
        [source] = env.sources.create_google_drive_sources(
            project_id=env.one,
            owner_user_id=env.sam,
            folders=[("f1", "Plans")],
            credentials={"refresh_token": "work:1"},
        )
        row = env.source(source.id)
        assert json.loads(decrypt_text(row.encrypted_credentials)) == {"refresh_token": "work:1"}
        return row.provider_metadata

    assert create() == {"account_id": "work"}
    env.google.identifies = False
    assert create() == {}


def test_an_unknown_account_waits_for_the_persons_other_sources(env) -> None:
    env.google.identifies = False
    first = env.connect(env.one, env.sam, "work:1", known=False)
    second = env.connect(env.two, env.sam, "home:1", known=False)
    env.connect(env.two, env.alex, "home:2", known=False)

    env.disconnect(env.one, first)
    assert env.google.revoked == []
    env.disconnect(env.two, second)
    assert env.google.revoked == ["home:1"]


def test_scheduler_forgets_access_of_sources_paused_earlier(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status=PAUSED_STATUS)

    assert env.sources.enqueue_due_sources() == 0

    assert env.source(source).encrypted_credentials is None
    assert env.google.revoked == ["work:1"]


@pytest.mark.parametrize("result", [False, RuntimeError("google down")])
def test_revocation_failure_does_not_block_removal(env, result) -> None:
    env.google.revoke_result = result
    source = env.connect(env.one, env.sam, "work:1")
    env.connect(env.one, env.alex, "home:1")

    env.disconnect(env.one, source)
    env.projects.delete(env.one)

    assert env.session.query(ConnectedSource).count() == 0
    assert env.google.revoked == ["work:1", "home:1"]


def test_only_owners_and_the_connecting_person_can_disconnect(env) -> None:
    source = env.connect(env.one, env.sam, "work:1")

    with pytest.raises(ConnectedSourceDisconnectForbiddenError):
        env.sources.disconnect(env.one, source, actor=Actor.web(env.alex), is_project_owner=False)
    assert env.source(source) is not None
    assert env.google.revoked == []

    env.sources.disconnect(env.one, source, actor=Actor.web(env.sam), is_project_owner=False)
    assert env.google.revoked == ["work:1"]


def _drive(status: int, body: str = "") -> tuple[GoogleDriveProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, text=body)

    return GoogleDriveProvider(
        client=httpx.Client(transport=httpx.MockTransport(handler))
    ), requests


def test_revoke_posts_refresh_token_to_google() -> None:
    provider, requests = _drive(200)

    assert provider.revoke({"refresh_token": "r", "access_token": "a"}) is True
    assert str(requests[0].url) == "https://oauth2.googleapis.com/revoke"
    assert requests[0].content == b"token=r"


def test_already_invalid_token_counts_as_revoked() -> None:
    provider, _ = _drive(400, '{"error": "invalid_token"}')

    assert provider.revoke({"refresh_token": "r"}) is True


def test_other_google_errors_report_failure() -> None:
    provider, _ = _drive(503, "unavailable")

    assert provider.revoke({"refresh_token": "r"}) is False


def test_account_id_asks_google_for_the_account_only() -> None:
    provider, requests = _drive(200, '{"user": {"permissionId": "123"}}')

    assert provider.account_id({"access_token": "a"}) == "123"
    assert requests[0].url.path == "/drive/v3/about"
    assert requests[0].url.params["fields"] == "user(permissionId)"


def test_cancelling_ends_access_that_no_source_uses(env) -> None:
    release = env.sources.release_unused_google_drive_access
    env.connect(env.two, env.alex, "work:1")

    release(user_id=env.sam, credentials={"refresh_token": "work:2"})
    assert env.google.revoked == []

    release(user_id=env.sam, credentials={"refresh_token": "home:1"})
    assert env.google.revoked == ["home:1"]


def test_cancelling_survives_a_google_failure(env) -> None:
    env.google.revoke_result = RuntimeError("google down")

    env.sources.release_unused_google_drive_access(
        user_id=env.sam, credentials={"refresh_token": "home:1"}
    )

    assert env.google.revoked == ["home:1"]


def _reconnect(env, source_id, *, user_id, token="new:1", is_project_owner=False):
    return env.sources.reconnect_google_drive_source(
        env.one,
        source_id,
        user_id=user_id,
        is_project_owner=is_project_owner,
        credentials={"refresh_token": token},
    )


def test_a_member_continues_a_folder_whose_person_left(env) -> None:
    source = env.connect(env.one, env.alex, "work:1")
    file_id = uuid4()
    env.session.add(
        File(
            id=file_id,
            project_id=env.one,
            filename="plan.md",
            mime_type="text/markdown",
            byte_size=1,
            sha256="x",
            storage_key="k",
            source_type="google_drive",
        )
    )
    env.session.flush()
    env.session.add(
        ConnectedSourceItem(
            connected_source_id=source,
            project_id=env.one,
            file_id=file_id,
            external_id="drive-file",
            name="plan.md",
        )
    )
    env.session.commit()
    row = env.source(source)
    row.status, row.encrypted_credentials = PAUSED_STATUS, None
    env.session.commit()

    _reconnect(env, source, user_id=env.sam)

    env.session.expire_all()
    row = env.source(source)
    assert (row.status, row.last_error, row.owner_user_id) == ("syncing", None, env.sam)
    assert json.loads(decrypt_text(row.encrypted_credentials)) == {"refresh_token": "new:1"}
    assert row.provider_metadata == {"account_id": "new"}
    assert env.queued == [{"connected_source_id": str(source)}]
    assert env.session.get(File, file_id).archived_at is None
    assert env.session.query(ConnectedSourceItem).one().file_id == file_id


def test_reconnecting_with_the_same_account_keeps_its_access(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status="error", last_error="expired")

    _reconnect(env, source, user_id=env.sam, token="work:2")

    assert env.google.revoked == []


def test_reconnecting_with_another_account_ends_the_old_access(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status="error")

    _reconnect(env, source, user_id=env.sam, token="home:1")

    assert env.google.revoked == ["work:1"]


def test_an_account_that_cannot_open_the_folder_changes_nothing(env) -> None:
    source = env.connect(env.one, env.sam, "work:1", status="error", last_error="expired")
    env.google.opens_folder = False

    with pytest.raises(ConnectedSourceReconnectError, match="cannot open the folder"):
        _reconnect(env, source, user_id=env.sam)

    row = env.source(source)
    assert (row.status, row.last_error) == ("error", "expired")
    assert json.loads(decrypt_text(row.encrypted_credentials)) == {"refresh_token": "work:1"}
    assert (env.queued, env.google.revoked) == ([], [])


@pytest.mark.parametrize(
    ("status", "who", "is_project_owner", "allowed"),
    [
        ("error", "alex", False, True),
        ("error", "sam", False, False),
        ("error", "sam", True, True),
        (PAUSED_STATUS, "sam", False, True),
        ("active", "alex", True, False),
        ("syncing", "alex", True, False),
    ],
)
def test_who_can_reconnect(env, status, who, is_project_owner, allowed) -> None:
    source = env.connect(env.one, env.alex, "work:1", status=status)
    user_id = getattr(env, who)

    assert (
        can_reconnect(env.source(source), user_id=user_id, is_project_owner=is_project_owner)
        is allowed
    )
    if allowed:
        _reconnect(env, source, user_id=user_id, is_project_owner=is_project_owner)
        return
    with pytest.raises(ConnectedSourceReconnectError):
        _reconnect(env, source, user_id=user_id, is_project_owner=is_project_owner)
    assert env.source(source).owner_user_id == env.alex


def test_a_source_of_another_project_is_not_found(env) -> None:
    source = env.connect(env.two, env.sam, "work:1", status="error")

    with pytest.raises(ConnectedSourceNotFoundError):
        _reconnect(env, source, user_id=env.sam)
