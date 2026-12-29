"""Line-item review and discrepancy resolutions (ADR-0072, docs/VERIFICATION_DESIGN.md).

- `extractions.reviewed_items`: the reviewer's rows next to the machine's (corrections, added
  and removed rows); the machine's result is never written.
- `extractions.resolved_discrepancies`: discrepancies a person kept the value of, with the
  value they kept, who, when and why.
- `review_events.machine_value`: the machine's original value for each review event (E4).
- `review_events.field` widened from 32 to 64 characters (`line_items[m12].unit_price`,
  discrepancy ids).

**Repair of a skipped 0006.** Until the live-list work reached `main`, `main` carried 0007 revising
0005 (see 0007's history). A database migrated from that history says "0007" but has no live-list
trigger, and `alembic upgrade` would never run 0006 for it. So 0008 first checks for the trigger
and, when it is missing, runs 0006's own upgrade. On every other path the trigger is there and
nothing happens. Covered by `tests/integration/test_migrations_db.py`.

Adding and widening columns is DDL; the append-only trigger on `review_events` refuses row
UPDATE and DELETE, not schema changes, so the audit stays append-only.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-15
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _repair_skipped_0006() -> None:
    found = (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM pg_trigger WHERE tgname = 'extraction_changes'"))
        .first()
    )
    if found is not None:
        return
    op.execute("DROP FUNCTION IF EXISTS notify_extraction_change()")
    path = Path(__file__).with_name("0006_extraction_notify.py")
    spec = importlib.util.spec_from_file_location("documind_migration_0006", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade()


def upgrade() -> None:
    _repair_skipped_0006()
    op.add_column(
        "extractions",
        sa.Column(
            "reviewed_items", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")
        ),
    )
    op.add_column(
        "extractions",
        sa.Column(
            "resolved_discrepancies",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.add_column("review_events", sa.Column("machine_value", sa.Text(), nullable=True))
    op.alter_column("review_events", "field", type_=sa.String(64), existing_type=sa.String(32))


def downgrade() -> None:
    # The audit is append-only: a downgrade must not rewrite it. If events with a field name
    # longer than 32 characters exist (written through 0008's endpoints), PostgreSQL refuses
    # the narrowing below and the downgrade stops with nothing changed.
    op.alter_column("review_events", "field", type_=sa.String(32), existing_type=sa.String(64))
    op.drop_column("review_events", "machine_value")
    op.drop_column("extractions", "resolved_discrepancies")
    op.drop_column("extractions", "reviewed_items")
