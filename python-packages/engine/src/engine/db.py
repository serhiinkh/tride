from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from engine.config import get_settings
from engine.models.base import Base  # re-exported for alembic env.py compat

__all__ = ["Base", "get_engine", "get_sessionmaker", "get_session"]


@lru_cache
def get_engine():
    return create_engine(get_settings().database_url, pool_pre_ping=True, future=True)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


def get_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session
