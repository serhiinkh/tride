from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet

from engine.config import get_settings


def _key() -> bytes:
    settings = get_settings()
    secret = (
        settings.connector_token_secret
        or settings.jwt_secret
        or "tride-local-connector-token-secret"
    )
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_text(value: str) -> str:
    return Fernet(_key()).encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(value: str) -> str:
    return Fernet(_key()).decrypt(value.encode("ascii")).decode("utf-8")
