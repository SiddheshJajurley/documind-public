"""Human review (Stage 4.1, docs/PHASE4_DESIGN.md): a version for optimistic locking, the review
status, the reviewed values next to the machine's, and an append-only audit table.

`review_events` cannot be changed: a trigger refuses every UPDATE, and every DELETE unless the
transaction has set `documind.purge = on` (only document deletion, Stage 4.3, does that, so a
deleted person's data does not survive in the audit).

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-26
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TRIGGER = """
CREATE FUNCTION review_events_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('documind.purge', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'review_events is append-only (%)', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER review_events_append_only
    BEFORE UPDATE OR DELETE ON review_events
    FOR EACH ROW EXECUTE FUNCTION review_events_append_only();
"""


def upgrade() -> None:
    op.add_column(
        "extractions", sa.Column("version", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column("extractions", sa.Column("review_status", sa.String(16)))
    op.add_column(
        "extractions", sa.Column("reviewed", JSONB(), nullable=False, server_default="{}")
    )
    op.create_check_constraint(
        "ck_extraction_review_status",
        "extractions",
        "review_status IS NULL OR review_status IN ('pending', 'approved', 'rejected')",
    )
    op.create_table(
        "review_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("extraction_id", UUID(as_uuid=True), nullable=True),
        sa.Column("document_sha256", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("reviewer", sa.String(100), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("field", sa.String(32)),
        sa.Column("old_value", sa.Text()),
        sa.Column("new_value", sa.Text()),
        sa.Column("note", sa.Text()),
        sa.Column("version", sa.Integer()),
    )
    op.create_index("ix_review_events_extraction", "review_events", ["extraction_id"])
    op.execute(TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER review_events_append_only ON review_events")
    op.execute("DROP FUNCTION review_events_append_only()")
    op.drop_index("ix_review_events_extraction", table_name="review_events")
    op.drop_table("review_events")
    op.drop_constraint("ck_extraction_review_status", "extractions")
    op.drop_column("extractions", "reviewed")
    op.drop_column("extractions", "review_status")
    op.drop_column("extractions", "version")
