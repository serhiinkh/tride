"""Set a user's password from the server (break-glass recovery, decision D-041).

With an identity provider configured, people sign in only through it, and an
admin created by provider sign-in has no password. If the provider breaks,
remove the `OIDC_*` values, restart the API, and set a password here for an
admin. Requires shell and database access, so it is operator-only.

Usage:
    make set-password EMAIL=admin@example.com
    uv run --package api python -m api.commands.set_password admin@example.com

The password is read from the terminal and never echoed or logged.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime, timezone

from engine.auth.passwords import hash_password
from engine.db import get_sessionmaker
from engine.repositories import UserRepository

MIN_LENGTH = 8


def set_password(email: str, password: str) -> str:
    """Set the password for the single user matching `email` (ignoring case).
    Activates a pending user. Returns the stored email."""
    if len(password) < MIN_LENGTH:
        raise ValueError(f"password must be at least {MIN_LENGTH} characters")
    with get_sessionmaker()() as session:
        matches = UserRepository(session).find_all_by_email_ci(email)
        if len(matches) != 1:
            raise LookupError(f"expected one user with email {email!r}, found {len(matches)}")
        user = matches[0]
        user.password_hash = hash_password(password)
        if user.activated_at is None:
            user.activated_at = datetime.now(timezone.utc)
        user.activation_token = None
        user.activation_token_hash = None
        user.activation_token_expires_at = None
        session.commit()
        return user.email


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    args = parser.parse_args()
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("Repeat password: "):
        print("passwords do not match", file=sys.stderr)
        return 1
    try:
        email = set_password(args.email, password)
    except (ValueError, LookupError) as e:
        print(e, file=sys.stderr)
        return 1
    print(f"password set for {email}. It works once no OIDC_* provider is configured.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
