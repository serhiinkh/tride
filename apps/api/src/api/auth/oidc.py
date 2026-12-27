"""Sign-in with an identity provider over OpenID Connect (decision D-041).

Authorization code flow with PKCE, run entirely by the API: the browser is
redirected to the provider and back to `/v1/auth/oidc/{provider}/callback`,
which verifies the ID token and sets the normal session cookie.

Supported providers are presets over the same generic code:

- Google: issuer `https://accounts.google.com`. The email must be verified
  (`email_verified`).
- Microsoft Entra ID: one tenant only (`OIDC_MICROSOFT_TENANT_ID`, a GUID).
  Entra's `email` claim is not verified by default, so the token must also carry
  `xms_edov` (email domain owner verified) as true. Both are optional claims
  that must be added to the app registration.

Only the verified email and the provider's stable subject leave this module.
Deciding whether that email may sign in is `AuthService.sign_in_with_identity`.
"""

from __future__ import annotations

import base64
import hashlib
import re
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from engine.config import Settings, get_settings

_HTTP_TIMEOUT = 10.0
_DISCOVERY_TTL_SECONDS = 3600
CLOCK_SKEW_SECONDS = 60
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class OIDCError(Exception):
    """The provider exchange or the ID token failed. `code` is shown to the
    browser as `/login?error=<code>`, never the underlying details."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class OIDCProvider:
    id: str
    label: str
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    # Extra issuer spellings the provider uses in ID tokens.
    issuer_aliases: tuple[str, ...] = ()
    tenant_id: str | None = None

    @property
    def accepted_issuers(self) -> tuple[str, ...]:
        return (self.issuer, *self.issuer_aliases)


@dataclass(frozen=True)
class VerifiedIdentity:
    provider: str
    issuer: str
    subject: str
    email: str
    name: str | None


def enabled_providers(settings: Settings | None = None) -> list[OIDCProvider]:
    """Providers with complete configuration, in display order."""
    s = settings or get_settings()
    providers: list[OIDCProvider] = []
    if s.oidc_google_client_id and s.oidc_google_client_secret:
        providers.append(
            OIDCProvider(
                id="google",
                label="Google",
                issuer="https://accounts.google.com",
                issuer_aliases=("accounts.google.com",),
                client_id=s.oidc_google_client_id,
                client_secret=s.oidc_google_client_secret,
            )
        )
    tenant = s.oidc_microsoft_tenant_id.strip()
    if s.oidc_microsoft_client_id and s.oidc_microsoft_client_secret and _GUID.match(tenant):
        providers.append(
            OIDCProvider(
                id="microsoft",
                label="Microsoft",
                issuer=f"https://login.microsoftonline.com/{tenant.lower()}/v2.0",
                client_id=s.oidc_microsoft_client_id,
                client_secret=s.oidc_microsoft_client_secret,
                tenant_id=tenant.lower(),
            )
        )
    return providers


def password_sign_in_enabled(settings: Settings | None = None) -> bool:
    """Passwords and activation links are off while a provider or IAP identifies people
    (decisions D-041 and D-089). Removing the `OIDC_*` and `IAP_PROJECT_NUMBER` values turns
    them back on, which is also the recovery path if sign-in becomes unusable."""
    s = settings or get_settings()
    return not enabled_providers(s) and not s.iap_project_number.strip()


def get_provider(provider_id: str) -> OIDCProvider | None:
    return next((p for p in enabled_providers() if p.id == provider_id), None)


def redirect_uri(provider: OIDCProvider) -> str:
    """The callback goes through the web origin (Vite proxy locally, the load
    balancer in cloud) so the session cookie lands on the app's origin."""
    return f"{get_settings().web_base_url.rstrip('/')}/v1/auth/oidc/{provider.id}/callback"


def code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorization_url(provider: OIDCProvider, *, state: str, nonce: str, verifier: str) -> str:
    endpoint = _discovery(provider)["authorization_endpoint"]
    params = {
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri(provider),
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{endpoint}?{urlencode(params)}"


def exchange_code(provider: OIDCProvider, *, code: str, verifier: str) -> str:
    """Trade the authorization code for an ID token (never logged)."""
    endpoint = _discovery(provider)["token_endpoint"]
    try:
        resp = httpx.post(
            endpoint,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri(provider),
                "client_id": provider.client_id,
                "client_secret": provider.client_secret,
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError as e:
        raise OIDCError("provider_unavailable", f"token request failed: {e}") from e
    if resp.status_code != 200:
        error = _safe_json(resp).get("error", resp.status_code)
        raise OIDCError("failed", f"token endpoint returned {error}")
    id_token = _safe_json(resp).get("id_token")
    if not isinstance(id_token, str):
        raise OIDCError("failed", "token response has no id_token")
    return id_token


def verify_id_token(provider: OIDCProvider, id_token: str, *, nonce: str) -> VerifiedIdentity:
    try:
        key = jwks_client(_discovery(provider)["jwks_uri"]).get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=["RS256"],
            audience=provider.client_id,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["iss", "sub", "aud", "exp", "iat"], "verify_iss": False},
        )
    except jwt.PyJWTError as e:
        raise OIDCError("failed", f"invalid id token: {e}") from e

    if claims.get("iss") not in provider.accepted_issuers:
        raise OIDCError("failed", "id token issuer does not match the provider")
    if claims.get("nonce") != nonce:
        raise OIDCError("failed", "id token nonce does not match")
    return VerifiedIdentity(
        provider=provider.id,
        issuer=provider.issuer,
        subject=str(claims["sub"]),
        email=_verified_email(provider, claims),
        name=_clean_name(claims.get("name")),
    )


def _verified_email(provider: OIDCProvider, claims: dict[str, Any]) -> str:
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        raise OIDCError("email_unverified", "id token has no email")
    if provider.tenant_id is not None:
        # Entra: only our tenant's accounts, and only domain-verified emails.
        if str(claims.get("tid", "")).lower() != provider.tenant_id:
            raise OIDCError("failed", "id token is from another tenant")
        verified = claims.get("xms_edov")
    else:
        verified = claims.get("email_verified")
    if verified not in (True, "true", "True", 1, "1"):
        raise OIDCError("email_unverified", "email is not verified by the provider")
    return email.strip()


def _clean_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name[:255] or None


def _safe_json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# --- discovery and signing keys (cached per process) ---

_discovery_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks_clients: dict[str, jwt.PyJWKClient] = {}
_cache_lock = Lock()


def _discovery(provider: OIDCProvider) -> dict[str, Any]:
    now = time.monotonic()
    with _cache_lock:
        cached = _discovery_cache.get(provider.issuer)
        if cached and now - cached[0] < _DISCOVERY_TTL_SECONDS:
            return cached[1]
    url = f"{provider.issuer}/.well-known/openid-configuration"
    try:
        resp = httpx.get(url, timeout=_HTTP_TIMEOUT)
        resp.raise_for_status()
        doc = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        raise OIDCError("provider_unavailable", f"discovery failed: {e}") from e
    missing = [k for k in ("authorization_endpoint", "token_endpoint", "jwks_uri") if k not in doc]
    if missing:
        raise OIDCError("provider_unavailable", f"discovery document lacks {missing}")
    with _cache_lock:
        _discovery_cache[provider.issuer] = (now, doc)
    return doc


def jwks_client(jwks_uri: str) -> jwt.PyJWKClient:
    with _cache_lock:
        client = _jwks_clients.get(jwks_uri)
        if client is None:
            client = jwt.PyJWKClient(jwks_uri, cache_keys=True, lifespan=_DISCOVERY_TTL_SECONDS)
            _jwks_clients[jwks_uri] = client
        return client
