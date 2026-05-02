"""User password hashing.

Separate from api_key.py because:
- API keys are random tokens (no user-supplied entropy); we hash for storage but
  never need salting strength against rainbow tables.
- User passwords are user-chosen; bcrypt with default cost factor (12) is the
  standard defence and lets us tune cost as hardware improves.
"""

import bcrypt


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False
