"""Opaque project-scoped API token helpers."""

from __future__ import annotations

import hashlib
import secrets

TOKEN_PREFIX = "tride_pt_"
DISPLAY_PREFIX_LENGTH = 18


def generate_project_token() -> str:
    return f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"


def hash_project_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def display_prefix(token: str) -> str:
    return token[:DISPLAY_PREFIX_LENGTH]
