"""Sign-in with an identity provider (decision D-041)."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.auth.oidc as oidc
import api.routers.auth_oidc as routes
from api.dependencies import get_auth_service
from api.services.auth_service import (
    AuthService,
    IdentityConflictError,
    NotInvitedError,
    PasswordNotSetError,
)
from api.services.project_service import AccountCreationNotAllowedError, ProjectService
from engine.config import get_settings

CLIENT_ID = "client-123.apps.googleusercontent.com"
TENANT = "11111111-2222-3333-4444-555555555555"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

GOOGLE = oidc.OIDCProvider(
    id="google",
    label="Google",
    issuer="https://accounts.google.com",
    issuer_aliases=("accounts.google.com",),
    client_id=CLIENT_ID,
    client_secret="secret",
)
MICROSOFT = oidc.OIDCProvider(
    id="microsoft",
    label="Microsoft",
    issuer=f"https://login.microsoftonline.com/{TENANT}/v2.0",
    client_id=CLIENT_ID,
    client_secret="secret",
    tenant_id=TENANT,
)


@pytest.fixture(autouse=True)
def local_keys(monkeypatch):
    """Serve discovery and signing keys locally instead of from the provider."""
    monkeypatch.setattr(
        oidc,
        "_discovery",
        lambda provider: {
            "authorization_endpoint": f"{provider.issuer}/authorize",
            "token_endpoint": f"{provider.issuer}/token",
            "jwks_uri": f"{provider.issuer}/keys",
        },
    )
    monkeypatch.setattr(
        oidc,
        "jwks_client",
        lambda uri: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=KEY.public_key())
        ),
    )


def _id_token(**overrides) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "sub": "google-sub-1",
        "aud": CLIENT_ID,
        "iat": now,
        "exp": now + 300,
        "nonce": "nonce-1",
        "email": "Pat@Example.com",
        "email_verified": True,
        "name": "Pat",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, KEY, algorithm="RS256")


# --- ID token checks ---


def test_valid_google_token_yields_verified_identity() -> None:
    identity = oidc.verify_id_token(GOOGLE, _id_token(), nonce="nonce-1")

    assert identity.email == "Pat@Example.com"
    assert identity.subject == "google-sub-1"
    assert identity.issuer == "https://accounts.google.com"
    assert identity.name == "Pat"


def test_google_short_issuer_spelling_is_accepted() -> None:
    identity = oidc.verify_id_token(GOOGLE, _id_token(iss="accounts.google.com"), nonce="nonce-1")

    assert identity.issuer == "https://accounts.google.com"


@pytest.mark.parametrize(
    ("claims", "nonce", "code"),
    [
        ({"email_verified": False}, "nonce-1", "email_unverified"),
        ({"email_verified": None}, "nonce-1", "email_unverified"),
        ({"email": None}, "nonce-1", "email_unverified"),
        ({}, "other-nonce", "failed"),
        ({"aud": "someone-else"}, "nonce-1", "failed"),
        ({"iss": "https://evil.example"}, "nonce-1", "failed"),
        ({"exp": int(time.time()) - 3600}, "nonce-1", "failed"),
    ],
)
def test_bad_google_tokens_are_refused(claims, nonce, code) -> None:
    with pytest.raises(oidc.OIDCError) as exc:
        oidc.verify_id_token(GOOGLE, _id_token(**claims), nonce=nonce)

    assert exc.value.code == code


def test_token_signed_by_another_key_is_refused() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time.time())
    token = jwt.encode(
        {"iss": GOOGLE.issuer, "sub": "x", "aud": CLIENT_ID, "iat": now, "exp": now + 60},
        other,
        algorithm="RS256",
    )

    with pytest.raises(oidc.OIDCError):
        oidc.verify_id_token(GOOGLE, token, nonce="nonce-1")


def test_microsoft_requires_own_tenant_and_domain_verified_email() -> None:
    base = {"iss": MICROSOFT.issuer, "tid": TENANT, "email_verified": None}

    ok = oidc.verify_id_token(MICROSOFT, _id_token(**base, xms_edov=True), nonce="nonce-1")
    assert ok.email == "Pat@Example.com"

    with pytest.raises(oidc.OIDCError) as unverified:
        oidc.verify_id_token(MICROSOFT, _id_token(**base), nonce="nonce-1")
    assert unverified.value.code == "email_unverified"

    with pytest.raises(oidc.OIDCError) as other_tenant:
        oidc.verify_id_token(
            MICROSOFT,
            _id_token(**{**base, "tid": "99999999-2222-3333-4444-555555555555"}, xms_edov=True),
            nonce="nonce-1",
        )
    assert other_tenant.value.code == "failed"


def test_providers_enabled_only_when_fully_configured() -> None:
    base = get_settings().model_copy(
        update={
            "oidc_google_client_id": "",
            "oidc_google_client_secret": "",
            "oidc_microsoft_client_id": "id",
            "oidc_microsoft_client_secret": "secret",
        }
    )

    assert (
        oidc.enabled_providers(base.model_copy(update={"oidc_microsoft_tenant_id": "common"})) == []
    )
    assert [
        p.id
        for p in oidc.enabled_providers(
            base.model_copy(update={"oidc_microsoft_tenant_id": TENANT})
        )
    ] == ["microsoft"]
    google_only = base.model_copy(
        update={
            "oidc_google_client_id": "g",
            "oidc_google_client_secret": "s",
            "oidc_microsoft_client_id": "",
        }
    )
    assert [p.id for p in oidc.enabled_providers(google_only)] == ["google"]


def test_authorization_url_uses_pkce_and_web_origin_callback() -> None:
    url = urlparse(oidc.authorization_url(GOOGLE, state="st", nonce="nn", verifier="v" * 64))
    params = parse_qs(url.query)

    assert params["code_challenge_method"] == ["S256"]
    assert params["code_challenge"] == [oidc.code_challenge("v" * 64)]
    assert params["scope"] == ["openid email profile"]
    assert params["redirect_uri"][0].endswith("/v1/auth/oidc/google/callback")
    assert params["redirect_uri"][0].startswith(get_settings().web_base_url)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/projects/1?x=2", "/projects/1?x=2"),
        ("https://evil.example", "/"),
        ("//evil.example", "/"),
        ("/\\evil.example", "/"),
        ("", "/"),
        (None, "/"),
    ],
)
def test_next_path_stays_in_the_app(value, expected) -> None:
    assert routes.safe_next(value) == expected


# --- account rules ---


def _user(**fields):
    base = dict(
        id=uuid4(),
        email="pat@example.com",
        name=None,
        is_admin=False,
        avatar_version=None,
        created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        password_hash=None,
        activated_at=None,
        activation_token=None,
        activation_token_hash="hash",
        activation_token_expires_at=datetime(2026, 12, 28, tzinfo=timezone.utc),
    )
    base.update(fields)
    return SimpleNamespace(**base)


class FakeIdentities:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def find(self, *, issuer, subject):
        return next((r for r in self.rows if r.issuer == issuer and r.subject == subject), None)

    def find_for_user(self, *, user_id, provider):
        return next((r for r in self.rows if r.user_id == user_id and r.provider == provider), None)

    def add(self, row):
        self.rows.append(row)


def _auth(users, identities=None) -> AuthService:
    users = users if isinstance(users, list) else list(users)

    def add(user):
        user.id = uuid4()
        user.created_at = datetime(2026, 12, 21, tzinfo=timezone.utc)
        user.avatar_version = None
        users.append(user)

    service = AuthService.__new__(AuthService)
    service._session = SimpleNamespace(commit=lambda: None, flush=lambda: None)
    service._users = SimpleNamespace(
        find_all_by_email_ci=lambda email: [
            u for u in users if u.email.lower() == email.strip().lower()
        ],
        find_by_id=lambda user_id: next((u for u in users if u.id == user_id), None),
        count=lambda: len(users),
        add=add,
    )
    service._identities = identities or FakeIdentities()
    return service


def _sign_in(service, subject="google-sub-1", email="Pat@Example.com"):
    return service.sign_in_with_identity(
        provider="google",
        issuer="https://accounts.google.com",
        subject=subject,
        email=email,
        name="Pat",
    )


def test_pending_invitation_is_accepted_and_linked() -> None:
    user = _user()
    identities = FakeIdentities()

    dto, session_token = _sign_in(_auth([user], identities))

    assert dto.id == user.id
    assert session_token
    assert user.activated_at is not None
    assert user.activation_token_hash is None
    assert user.name == "Pat"
    assert [(r.subject, r.user_id) for r in identities.rows] == [("google-sub-1", user.id)]


def test_existing_user_keeps_their_name_and_signs_in() -> None:
    user = _user(name="Patricia", activated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))

    dto, _ = _sign_in(_auth([user]))

    assert dto.name == "Patricia"


def test_unknown_email_is_not_invited() -> None:
    with pytest.raises(NotInvitedError):
        _sign_in(_auth([_user(email="someone@else.com")]))


def test_linked_account_signs_in_even_after_email_change() -> None:
    user = _user(activated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    identities = FakeIdentities()
    _sign_in(_auth([user], identities))

    dto, _ = _sign_in(_auth([user], identities), email="new-address@example.com")

    assert dto.id == user.id
    assert identities.rows[0].email == "new-address@example.com"


def test_second_provider_account_claiming_same_email_is_refused() -> None:
    user = _user()
    identities = FakeIdentities()
    _sign_in(_auth([user], identities), subject="google-sub-1")

    with pytest.raises(IdentityConflictError):
        _sign_in(_auth([user], identities), subject="google-sub-2")


def test_email_matching_several_users_is_refused() -> None:
    users = [_user(email="pat@example.com"), _user(email="PAT@example.com")]

    with pytest.raises(IdentityConflictError):
        _sign_in(_auth(users))


def test_first_provider_sign_in_on_empty_install_creates_admin() -> None:
    users: list = []

    dto, _ = _sign_in(_auth(users))

    assert dto.is_admin is True
    assert users[0].activated_at is not None
    assert users[0].password_hash is None


def test_bootstrap_through_provider_respects_pinned_admin_email(monkeypatch) -> None:
    import api.services.auth_service as auth_module

    pinned = get_settings().model_copy(update={"bootstrap_admin_email": "owner@example.com"})
    monkeypatch.setattr(auth_module, "get_settings", lambda: pinned)

    with pytest.raises(NotInvitedError):
        _sign_in(_auth([]), email="someone@example.com")
    dto, _ = _sign_in(_auth([]), email="Owner@Example.com")
    assert dto.is_admin is True


def test_password_login_for_provider_only_account_is_explained() -> None:
    user = _user(activated_at=datetime(2026, 1, 1, tzinfo=timezone.utc), password_hash=None)
    service = AuthService.__new__(AuthService)
    service._users = SimpleNamespace(find_by_email=lambda email: user)

    with pytest.raises(PasswordNotSetError):
        service.login(email=user.email, password="whatever-password")


# --- invitations without links ---


def _project_service(users_by_email: dict) -> tuple[ProjectService, list]:
    created: list = []
    service = ProjectService.__new__(ProjectService)
    service._session = SimpleNamespace(commit=lambda: None, rollback=lambda: None)

    def find_by_id(user_id):
        return next((u for u in [*users_by_email.values(), *created] if u.id == user_id), None)

    service._users = SimpleNamespace(
        find_by_email=lambda email: users_by_email.get(email),
        find_all_by_email_ci=lambda email: [],
        find_by_id=find_by_id,
    )
    members: list = []
    service._members = SimpleNamespace(
        add=members.append,
        find=lambda project_id, user_id: next(
            (
                SimpleNamespace(
                    project_id=m.project_id,
                    user_id=m.user_id,
                    role=m.role,
                    added_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
                )
                for m in members
                if m.user_id == user_id
            ),
            None,
        ),
    )
    return service, created


def test_owner_can_invite_new_email_when_sign_in_is_configured(monkeypatch) -> None:
    import api.services.project_service as project_service_module

    service, created = _project_service({})

    class FakeAuth:
        def __init__(self, session):
            pass

        def invite_for_sign_in(self, *, email):
            user = _user(email=email, activation_token_hash=None, avatar_url=None)
            created.append(user)
            return user

        def invite(self, *, email):
            raise AssertionError("a non-admin must not get an activation link")

    monkeypatch.setattr(project_service_module, "AuthService", FakeAuth)

    dto, activation_token = service.add_member(
        project_id=uuid4(), email="new@example.com", sign_in_invites=True
    )

    assert activation_token is None
    assert dto.is_pending is True
    assert created[0].activation_token_hash is None


def test_admin_gets_no_link_when_sign_in_is_configured(monkeypatch) -> None:
    import api.services.project_service as project_service_module

    service, created = _project_service({})

    class FakeAuth:
        def __init__(self, session):
            pass

        def invite_for_sign_in(self, *, email):
            user = _user(email=email, activation_token_hash=None, avatar_url=None)
            created.append(user)
            return user

        def invite(self, *, email):
            raise AssertionError("no activation links while a provider is configured")

    monkeypatch.setattr(project_service_module, "AuthService", FakeAuth)

    _, activation_token = service.add_member(
        project_id=uuid4(), email="new@example.com", can_create_accounts=True, sign_in_invites=True
    )

    assert activation_token is None


def test_owner_cannot_invite_new_email_without_sign_in() -> None:
    service, _ = _project_service({})

    with pytest.raises(AccountCreationNotAllowedError):
        service.add_member(project_id=uuid4(), email="new@example.com", sign_in_invites=False)


# --- routes ---


class RecordingAuth:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[dict] = []

    def sign_in_with_identity(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(id=uuid4()), "session-token"


def _client(monkeypatch, auth: RecordingAuth) -> TestClient:
    monkeypatch.setattr(routes, "get_provider", lambda pid: GOOGLE if pid == "google" else None)
    monkeypatch.setattr(routes, "exchange_code", lambda provider, *, code, verifier: _id_token())
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_auth_service] = lambda: auth
    return TestClient(app, base_url="http://localhost:15173", follow_redirects=False)


def _start(client: TestClient, next_path: str = "/projects/42") -> tuple[str, str]:
    resp = client.get("/v1/auth/oidc/google/start", params={"next": next_path})
    assert resp.status_code == 302
    params = parse_qs(urlparse(resp.headers["location"]).query)
    flow_cookie = resp.cookies.get(routes.FLOW_COOKIE)
    assert flow_cookie
    set_cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie
    assert "path=/v1/auth/oidc" in set_cookie
    return params["state"][0], params["nonce"][0]


def test_full_redirect_flow_signs_in_and_returns_to_next(monkeypatch) -> None:
    auth = RecordingAuth()
    client = _client(monkeypatch, auth)
    state, nonce = _start(client)
    monkeypatch.setattr(
        routes, "exchange_code", lambda provider, *, code, verifier: _id_token(nonce=nonce)
    )

    resp = client.get("/v1/auth/oidc/google/callback", params={"code": "c", "state": state})

    assert resp.status_code == 302
    assert resp.headers["location"] == "/projects/42"
    assert any("session=session-token" in c for c in resp.headers.get_list("set-cookie"))
    assert auth.calls[0]["email"] == "Pat@Example.com"
    assert auth.calls[0]["subject"] == "google-sub-1"


def test_callback_with_wrong_state_is_refused(monkeypatch) -> None:
    auth = RecordingAuth()
    client = _client(monkeypatch, auth)
    _start(client)

    resp = client.get("/v1/auth/oidc/google/callback", params={"code": "c", "state": "forged"})

    assert resp.headers["location"] == "/login?error=failed"
    assert auth.calls == []


def test_callback_without_flow_cookie_is_refused(monkeypatch) -> None:
    client = _client(monkeypatch, RecordingAuth())

    resp = client.get("/v1/auth/oidc/google/callback", params={"code": "c", "state": "s"})

    assert resp.headers["location"] == "/login?error=expired"


def test_uninvited_email_is_sent_back_to_login(monkeypatch) -> None:
    client = _client(monkeypatch, RecordingAuth(NotInvitedError("x")))
    state, nonce = _start(client)
    monkeypatch.setattr(
        routes, "exchange_code", lambda provider, *, code, verifier: _id_token(nonce=nonce)
    )

    resp = client.get("/v1/auth/oidc/google/callback", params={"code": "c", "state": state})

    assert resp.headers["location"] == "/login?error=not_invited"
    assert not any("session=" in c for c in resp.headers.get_list("set-cookie"))


def test_cancelled_at_provider(monkeypatch) -> None:
    client = _client(monkeypatch, RecordingAuth())

    resp = client.get("/v1/auth/oidc/google/callback", params={"error": "access_denied"})

    assert resp.headers["location"] == "/login?error=cancelled"


def test_providers_endpoint_lists_start_urls(monkeypatch) -> None:
    monkeypatch.setattr(routes, "enabled_providers", lambda: [GOOGLE])
    client = _client(monkeypatch, RecordingAuth())

    assert client.get("/v1/auth/providers").json() == [
        {"id": "google", "label": "Google", "start_url": "/v1/auth/oidc/google/start"}
    ]


# --- password paths are off while a provider is configured ---


def test_password_routes_are_refused_when_a_provider_is_configured(monkeypatch) -> None:
    import api.routers.auth as password_routes

    monkeypatch.setattr(password_routes, "enabled_providers", lambda: [GOOGLE])
    monkeypatch.setattr(password_routes, "password_sign_in_enabled", lambda: False)
    app = FastAPI()
    app.include_router(password_routes.router)
    app.dependency_overrides[get_auth_service] = lambda: SimpleNamespace()
    client = TestClient(app)

    responses = [
        client.post("/v1/auth/login", json={"email": "a@b.co", "password": "password123"}),
        client.post("/v1/auth/register", json={"email": "a@b.co", "password": "password123"}),
        client.get("/v1/auth/invitation/some-token"),
        client.post("/v1/auth/activate", json={"token": "t", "password": "password123"}),
    ]

    assert [r.status_code for r in responses] == [403, 403, 403, 403]
    assert "Continue with Google" in responses[0].json()["detail"]


def test_resend_invite_is_refused_when_a_provider_is_configured(monkeypatch) -> None:
    from fastapi import HTTPException

    import api.routers.projects.members as members_routes
    from api.auth.membership import MemberContext, Role
    from engine.dto import UserDTO

    monkeypatch.setattr(members_routes, "password_sign_in_enabled", lambda: False)
    admin = MemberContext(
        user=UserDTO(
            id=uuid4(),
            email="admin@example.com",
            name="Admin",
            is_admin=True,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        project_id=uuid4(),
        role=Role.owner,
    )

    with pytest.raises(HTTPException) as exc:
        members_routes.resend_invite(
            member_user_id=uuid4(), project_member=admin, svc=None, auth=None
        )

    assert exc.value.status_code == 409


def test_password_sign_in_follows_provider_configuration() -> None:
    settings = get_settings().model_copy(
        update={"oidc_google_client_id": "", "oidc_google_client_secret": ""}
    )
    assert oidc.password_sign_in_enabled(settings) is True
    assert (
        oidc.password_sign_in_enabled(
            settings.model_copy(
                update={"oidc_google_client_id": "g", "oidc_google_client_secret": "s"}
            )
        )
        is False
    )
