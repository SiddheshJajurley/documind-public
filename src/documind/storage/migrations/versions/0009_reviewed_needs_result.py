"""A reviewed extraction always has a finished machine result (audit F-01, remediation R-02).

`review_status` is set by a person's first review write; from then on the row must stay
`succeeded` with a `result`. The worker no longer touches reviewed rows (storage/db.py
`start_attempt`, `finish`, `save_part`); this constraint makes the database refuse any other
writer that would blank or replace the basis of a review (an error path writing status
`failed` with no result over an approved row, a manual UPDATE).

Added NOT VALID: enforced for every new write, without scanning existing rows, so rows already
damaged by the old behaviour cannot block the upgrade. Check them with
`SELECT id FROM extractions WHERE review_status IS NOT NULL AND (status <> 'succeeded' OR result
IS NULL)`, repair them, then `ALTER TABLE extractions VALIDATE CONSTRAINT
ck_extraction_reviewed_has_result`.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-15
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

CHECK = "review_status IS NULL OR (status = 'succeeded' AND result IS NOT NULL)"


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE extractions ADD CONSTRAINT ck_extraction_reviewed_has_result "
        f"CHECK ({CHECK}) NOT VALID"
    )


def downgrade() -> None:
    op.drop_constraint("ck_extraction_reviewed_has_result", "extractions", type_="check")
