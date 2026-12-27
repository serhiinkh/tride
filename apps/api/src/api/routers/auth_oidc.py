"""Sign-in with an identity provider (decision D-041).

- `GET /v1/auth/providers` lists configured providers for the login page.
- `GET /v1/auth/oidc/{provider}/start` redirects to the provider. The flow's
  state, nonce and PKCE verifier travel in a short-lived signed cookie scoped
  to `/v1/auth/oidc` (SameSite=Lax, so it comes back on the provider redirect).
- `GET /v1/auth/oidc/{provider}/callback` verifies the ID token, signs the user
  in with the normal session cookie and redirects into the app. Failures
  redirect to `/login?error=<code>`.
- `GET /v1/auth/iap` signs in with the account that IAP already checked (decision D-089).
"""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Cookie, Depends, Header, Query, Response
from fastapi.responses import RedirectResponse

from api.auth.cookie import set_session_cookie
from api.auth.iap import IAP_HEADER, verify_iap_token
from api.auth.oidc import (
    OIDCError,
    VerifiedIdentity,
    authorization_url,
    enabled_providers,
    exchange_code,
    get_provider,
    verify_id_token,
)
from api.dependencies import get_auth_service
from api.schemas import SignInProviderOut
from api.services.auth_service import AuthService, IdentityConflictError, NotInvitedError
from engine.auth.tokens import InvalidTokenError, issue_signed, verify_signed
from engine.config import get_settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])
log = logging.getLogger(__name__)

FLOW_COOKIE = "tride_oidc_flow"
FLOW_COOKIE_PATH = "/v1/auth/oidc"
_FLOW_AUDIENCE = "tride-oidc-flow"
_FLOW_TTL = timedelta(minutes=10)


@router.get("/providers", response_model=list[SignInProviderOut])
def list_providers() -> list[SignInProviderOut]:
    iap = [SignInProviderOut(id="iap", label="Google", start_url="/v1/auth/iap")]
    return (iap if get_settings().iap_project_number.strip() else []) + [
        SignInProviderOut(id=p.id, label=p.label, start_url=f"/v1/auth/oidc/{p.id}/start")
        for p in enabled_providers()
    ]


@router.get("/oidc/{provider_id}/start", include_in_schema=False)
def start(provider_id: str, next: str = Query(default="/")) -> Response:
    provider = get_provider(provider_id)
    if provider is None:
        return _to_login("unknown_provider")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    try:
        url = authorization_url(provider, state=state, nonce=nonce, verifier=verifier)
    except OIDCError as e:
        log.warning("sign-in start failed: provider=%s error=%s", provider.id, e)
        return _to_login(e.code)
    flow = issue_signed(
        {"p": provider.id, "s": state, "n": nonce, "v": verifier, "next": safe_next(next)},
        audience=_FLOW_AUDIENCE,
        ttl=_FLOW_TTL,
    )
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        FLOW_COOKIE,
        flow,
        max_age=int(_FLOW_TTL.total_seconds()),
        httponly=True,
        secure=get_settings().jwt_cookie_secure,
        samesite="lax",
        path=FLOW_COOKIE_PATH,
    )
    return response


@router.get("/oidc/{provider_id}/callback", include_in_schema=False)
def callback(
    provider_id: str,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    flow_cookie: str | None = Cookie(default=None, alias=FLOW_COOKIE),
    auth: AuthService = Depends(get_auth_service),
) -> Response:
    if error:
        # The user cancelled or the provider refused. Its message isn't shown.
        return _to_login("cancelled" if error == "access_denied" else "failed")
    provider = get_provider(provider_id)
    if provider is None:
        return _to_login("unknown_provider")
    try:
        flow = verify_signed(flow_cookie or "", audience=_FLOW_AUDIENCE)
    except InvalidTokenError:
        return _to_login("expired")
    if (
        flow.get("p") != provider.id
        or not code
        or not state
        or not secrets.compare_digest(str(flow.get("s", "")), state)
    ):
        return _to_login("failed")

    try:
        id_token = exchange_code(provider, code=code, verifier=str(flow["v"]))
        identity = verify_id_token(provider, id_token, nonce=str(flow["n"]))
    except OIDCError as e:
        log.warning("sign-in failed: provider=%s error=%s", provider.id, e)
        return _to_login(e.code)

    return _sign_in(auth, identity, next_path=str(flow.get("next", "/")))


@router.get("/iap", include_in_schema=False)
def sign_in_with_iap(
    next: str = Query(default="/"),
    token: str | None = Header(default=None, alias=IAP_HEADER),
    auth: AuthService = Depends(get_auth_service),
) -> Response:
    try:
        identity = verify_iap_token(token)
    except OIDCError as e:
        log.warning("sign-in failed: provider=iap error=%s", e)
        return _to_login(e.code)
    return _sign_in(auth, identity, next_path=next)


def _sign_in(auth: AuthService, identity: VerifiedIdentity, *, next_path: str) -> Response:
    try:
        _, session_token = auth.sign_in_with_identity(
            provider=identity.provider,
            issuer=identity.issuer,
            subject=identity.subject,
            email=identity.email,
            name=identity.name,
        )
    except NotInvitedError:
        log.info("sign-in refused, not invited: provider=%s", identity.provider)
        return _to_login("not_invited")
    except IdentityConflictError:
        return _to_login("identity_conflict")

    response = RedirectResponse(safe_next(next_path), status_code=302)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_COOKIE_PATH)
    set_session_cookie(response, session_token)
    return response


def safe_next(value: str | None) -> str:
    """Only same-origin paths, so the redirect after sign-in can't leave the app."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


def _to_login(error: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?error={quote(error)}", status_code=302)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_COOKIE_PATH)
    return response
