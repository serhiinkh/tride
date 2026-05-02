"""API key generation and verification.

Format: `rag_<24-url-safe-chars>`. We store the prefix (`rag_<first 8>`) for
indexed lookup and a bcrypt hash of the full key. The full key is shown to
the operator once at creation and never persisted.
"""

import secrets

import bcrypt

_PREFIX = "rag_"
_TOKEN_LEN = 24  # url-safe characters after the prefix


def generate_api_key() -> tuple[str, str]:
    """Returns (full_key, lookup_prefix)."""
    token = secrets.token_urlsafe(_TOKEN_LEN)[:_TOKEN_LEN]
    full = f"{_PREFIX}{token}"
    return full, full[: len(_PREFIX) + 8]


def hash_key(full_key: str) -> str:
    return bcrypt.hashpw(full_key.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_key(full_key: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(full_key.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def lookup_prefix(full_key: str) -> str:
    return full_key[: len(_PREFIX) + 8]
