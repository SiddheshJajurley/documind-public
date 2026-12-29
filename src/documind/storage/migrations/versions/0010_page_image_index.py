"""An index for "does any extraction use this page image?" (ADR-0076), asked for every file on
every deletion, discarded result and fsck repair, under the content's lock. Only an addition: no
row changes.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

NAME = "ix_extractions_page_image_sha256"


def upgrade() -> None:
    op.create_index(NAME, "extractions", ["page_image_sha256"])


def downgrade() -> None:
    op.drop_index(NAME, table_name="extractions")
