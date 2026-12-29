"""The extraction fingerprint (ADR-0069): what produced each extraction, stored with it.

`config_sha256` is the fingerprint's hash and keys the extraction (one row per document,
fingerprint and part); this column keeps the record itself (settings, learned files, OCR
versions and data, tagger files, the LLM's served model), so a result can be traced to the exact
setup. Nullable: rows from before it stay as they are, readable, with no record.

**History:** first written to revise 0005, while the live-list migration `0006_extraction_notify`
(another line of work, also revising 0005) was not yet committed. Re-parented on 0006 when the
two met (sprint 1, S3), so there is one head. Safe because 0007 was applied to no production or
development database then (production at 0005, development at 0006; only disposable test
databases had it). Checked by `tests/integration/test_migrations_db.py`.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-14
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("extractions", sa.Column("fingerprint", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("extractions", "fingerprint")
