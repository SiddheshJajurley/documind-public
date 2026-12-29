"""Alembic environment. The database URL comes from the Alembic config (set by
`documind.storage.migrate`), never from a file in the repository."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from documind.storage.models import Base

config = context.config


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
