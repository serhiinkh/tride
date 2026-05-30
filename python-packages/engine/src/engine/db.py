from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from engine.config import Settings, get_settings
from engine.models.base import Base  # re-exported for alembic env.py compat

__all__ = ["Base", "get_engine", "get_sessionmaker", "get_session"]


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if settings.cloud_sql_connection_name:
        return _cloud_sql_iam_engine(settings)
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_recycle=settings.database_pool_recycle_seconds,
        future=True,
    )


def _cloud_sql_iam_engine(settings: Settings) -> Engine:
    if not settings.cloud_sql_connection_name:
        raise RuntimeError("CLOUD_SQL_CONNECTION_NAME is required for Cloud SQL IAM connections")
    if not settings.database_user:
        raise RuntimeError("DATABASE_USER is required for Cloud SQL IAM connections")

    # lazy: optional cloud-only dependency; local URL mode must not import it.
    from google.cloud.sql.connector import Connector, IPTypes

    connector = Connector()

    def getconn():
        return connector.connect(
            settings.cloud_sql_connection_name,
            "pg8000",
            user=settings.database_user,
            db=settings.database_name,
            enable_iam_auth=True,
            ip_type=IPTypes.PRIVATE,
        )

    return create_engine(
        "postgresql+pg8000://",
        creator=getconn,
        pool_pre_ping=True,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_recycle=settings.database_pool_recycle_seconds,
        future=True,
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


def get_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session
