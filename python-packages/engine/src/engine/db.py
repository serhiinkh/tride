import asyncio
import threading
import time
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from engine.config import Settings, get_settings
from engine.models.base import Base  # re-exported for alembic env.py compat
from engine.readers import NOBODY, read_as

__all__ = [
    "Base",
    "DatabaseUnavailableError",
    "get_engine",
    "get_session",
    "get_sessionmaker",
    "is_database_unavailable",
]

# A first connection in the cloud also fetches a certificate, so this is not shorter.
CONNECT_SECONDS = 10


class DatabaseUnavailableError(Exception):
    """No connection to the database: stopped, restarting or not reachable."""


def is_database_unavailable(error: BaseException) -> bool:
    if isinstance(error, DatabaseUnavailableError):
        return True
    if not isinstance(error, DBAPIError):
        return False
    # Lost during a query, or never connected. Other operational errors, such as a deadlock,
    # belong to one query and say nothing about the database.
    return error.connection_invalidated or (
        isinstance(error, OperationalError) and error.statement is None
    )


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if settings.cloud_sql_connection_name:
        return _cloud_sql_iam_engine(settings)
    url = make_url(settings.database_url)
    limited = url.drivername == "postgresql+psycopg" and "connect_timeout" not in url.query
    return create_engine(
        settings.database_url,
        connect_args={"connect_timeout": CONNECT_SECONDS} if limited else {},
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

    # The connector has no time limit of its own for a database that does not answer, which
    # takes over two minutes. With its loop here, an attempt can be given up.
    loop = asyncio.new_event_loop()
    connector = Connector(loop=loop)
    threading.Thread(target=loop.run_forever, name="cloud-sql", daemon=True).start()

    async def connect(deadline: float):
        # One attempt can block the others. Those that waited too long must not run after it.
        if time.monotonic() > deadline:
            raise TimeoutError
        return await connector.connect_async(
            settings.cloud_sql_connection_name,
            "pg8000",
            user=settings.database_user,
            db=settings.database_name,
            enable_iam_auth=True,
            ip_type=IPTypes.PRIVATE,
        )

    def getconn():
        deadline = time.monotonic() + CONNECT_SECONDS
        attempt = asyncio.run_coroutine_threadsafe(connect(deadline), loop)
        try:
            return attempt.result(timeout=CONNECT_SECONDS)
        except Exception as error:
            attempt.cancel()
            raise DatabaseUnavailableError(f"{type(error).__name__}: {error}") from error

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
    """The session of a request. Until the request says who reads (`read_as`), connected
    files stay hidden."""
    with get_sessionmaker()() as session:
        read_as(session, NOBODY)
        yield session
