"""The page image an extraction's boxes are measured on (review page).

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("extractions", sa.Column("page_image_sha256", sa.String(64)))
    op.create_index("ix_extractions_created_at", "extractions", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_extractions_created_at", table_name="extractions")
    op.drop_column("extractions", "page_image_sha256")
