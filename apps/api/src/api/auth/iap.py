"""Sign-in with the Google account that Identity-Aware Proxy (IAP) already checked.

In the cloud, IAP stands in front of the app and adds a signed token to every request. Tride
verifies it, so people do not sign in twice. Whether that email has a Tride account is decided
by `AuthService.sign_in_with_identity`, as for every other provider.

The plain `x-goog-authenticated-user-*` headers are not signed. Never use them.
"""

from __future__ import annotations

import re

import jwt

from api.auth.oidc import CLOCK_SKEW_SECONDS, OIDCError, VerifiedIdentity, jwks_client
from engine.config import get_settings

IAP_HEADER = "x-goog-iap-jwt-assertion"
IAP_ISSUER = "https://cloud.google.com/iap"
_KEYS_URL = "https://www.gstatic.com/iap/verify/public_key-jwk"
_GOOGLE_ACCOUNT = "accounts.google.com:"


def verify_iap_token(token: str | None) -> VerifiedIdentity:
    project_number = get_settings().iap_project_number.strip()
    if not project_number:
        raise OIDCError("unknown_provider", "IAP sign-in is not configured")
    if not token:
        raise OIDCError("failed", "the request did not come through IAP")
    try:
        key = jwks_client(_KEYS_URL).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["ES256"],
            issuer=IAP_ISSUER,
            leeway=CLOCK_SKEW_SECONDS,
            # The audience is checked below.
            options={"require": ["iss", "sub", "aud", "exp", "iat"], "verify_aud": False},
        )
    except jwt.PyJWTError as e:
        raise OIDCError("failed", f"invalid IAP token: {e}") from e

    # The audience names one load balancer backend. Terraform cannot pass its ID, because the
    # backend is created after this service, so any backend of this project is accepted. IAP
    # replaces the header on every request, so a token from another one cannot be sent here.
    audience = rf"/projects/{re.escape(project_number)}/global/backendServices/\d+"
    if not re.fullmatch(audience, str(claims["aud"])):
        raise OIDCError("failed", "the IAP token is for another project")

    # With Identity Platform, IAP also passes emails that nobody verified.
    subject = str(claims["sub"])
    if not subject.startswith(_GOOGLE_ACCOUNT):
        raise OIDCError("email_unverified", "the IAP identity is not a Google account")
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        raise OIDCError("email_unverified", "the IAP token has no email")
    return VerifiedIdentity(
        provider="iap", issuer=IAP_ISSUER, subject=subject, email=email.strip(), name=None
    )
