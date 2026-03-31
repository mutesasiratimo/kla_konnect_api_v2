"""
Alembic env: use app's DATABASE_URL and metadata.
Import all models so metadata is populated for autogenerate.
"""
import os
import sys

# Project root on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Import app config and metadata (after path is set)
from app.core.config import get_settings
from app.db.database import metadata

# Import all models so their tables are attached to metadata
from app.models import (
    commute,
    incident,
    location,
    news,
    revenue,
    route_chart,
    stage,
    subscription_package,
    transaction,
    travel_cards,
    user,
    wallet,
)  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = metadata


def get_url():
    settings = get_settings()
    return settings.DATABASE_URL or "sqlite:///./dmmp_api_v2.db"


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (no DB connection)."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (with DB connection)."""
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
