"""`python -m documind admin migrate`: bring a database up to date.

1. Alembic upgrades our own tables (documents, extractions) to the latest revision.
2. Procrastinate's queue schema is applied if it is not there yet. It is not an Alembic
   revision: Procrastinate versions its own SQL, and mixing the two would tie our migration
   history to its internals (docs/STAGE_1_6_DESIGN.md).
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from documind.storage.db import engine_for

MIGRATIONS = Path(__file__).parent / "migrations"


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def upgrade(database_url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(database_url), revision)


def downgrade(database_url: str, revision: str = "base") -> None:
    command.downgrade(alembic_config(database_url), revision)


def queue_schema_present(database_url: str) -> bool:
    return "procrastinate_jobs" in inspect(engine_for(database_url)).get_table_names()


def apply_queue_schema(database_url: str) -> bool:
    """Apply Procrastinate's schema once. Returns True if it was applied now."""
    if queue_schema_present(database_url):
        return False
    from documind.jobs.queue import job_app

    with job_app.open():
        job_app.schema_manager.apply_schema()
    return True


def migrate(database_url: str) -> dict:
    upgrade(database_url)
    return {"alembic": "head", "queue_schema_applied_now": apply_queue_schema(database_url)}
