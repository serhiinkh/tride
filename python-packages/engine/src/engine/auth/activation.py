"""Activation token hashing.

Activation tokens let whoever holds them set an account's password, so only
their SHA-256 hex digest is stored (security review S-6). Migration 0028 uses
the same digest (`encode(sha256(convert_to(token, 'UTF8')), 'hex')`) to backfill
tokens issued before hashing, so the two must stay in sync.
"""

from __future__ import annotations

import hashlib


def hash_activation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
