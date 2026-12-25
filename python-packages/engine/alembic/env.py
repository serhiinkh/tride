import logging
import os
from logging.config import fileConfig

from alembic import context
from pgvector.sqlalchemy import Vector
from sqlalchemy import text

from engine.config import get_settings
from engine.db import Base, get_engine
from engine import models  # noqa: F401  -- registers models on Base.metadata

log = logging.getLogger("alembic.runtime.migration")

config = context.config
config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def compare_type(ctx, inspected_column, metadata_column, inspected_type, metadata_type):
    """The database owns the vector size, so the model has none to compare."""
    return False if isinstance(metadata_type, Vector) else None


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=compare_type
        )
        with context.begin_transaction():
            context.run_migrations()
            grant_to_additional_users(connection)


def grant_to_additional_users(connection) -> None:
    """Grant table+sequence privileges on the public schema to extra DB users.

    Tables are owned by whoever ran the migration (in cloud: api-sa). Other
    services connect as separate IAM users (worker-sa) and would otherwise see
    "permission denied". ALTER DEFAULT PRIVILEGES covers tables created by
    later migrations too. Idempotent: GRANTs already in place are no-ops.

    Driven by the DATABASE_GRANT_USERS env var (comma-separated). Unset = skip.
    """
    raw = os.environ.get("DATABASE_GRANT_USERS", "").strip()
    if not raw:
        return
    users = [u.strip() for u in raw.split(",") if u.strip()]
    for user in users:
        # Env-supplied operator value; quote with PostgreSQL identifier rules
        # (double-quote, embedded " doubled). Not a parameter binding because
        # GRANT does not accept bind parameters for role names.
        quoted = '"' + user.replace('"', '""') + '"'
        log.info("granting public-schema privileges to %s", user)
        for stmt in (
            f"GRANT USAGE ON SCHEMA public TO {quoted}",
            f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {quoted}",
            f"GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO {quoted}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {quoted}",
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO {quoted}",
        ):
            connection.execute(text(stmt))


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
