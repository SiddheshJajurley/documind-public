"""Several documents in one file (Stage 6.1, docs/PHASE6_DESIGN.md): an extraction is one part of
its file, with the pages it covers. Part 0 is the extraction the upload creates and the job
processes; the job writes parts 1..n beside it when the file holds more documents.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "extractions", sa.Column("part", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "extractions", sa.Column("parts", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column("extractions", sa.Column("page_from", sa.Integer()))
    op.add_column("extractions", sa.Column("page_to", sa.Integer()))
    op.drop_constraint("uq_extraction_document_config", "extractions")
    op.create_unique_constraint(
        "uq_extraction_document_config_part",
        "extractions",
        ["document_id", "config_sha256", "part"],
    )


def downgrade() -> None:
    op.execute("DELETE FROM extractions WHERE part > 0")
    op.drop_constraint("uq_extraction_document_config_part", "extractions")
    op.create_unique_constraint(
        "uq_extraction_document_config", "extractions", ["document_id", "config_sha256"]
    )
    op.drop_column("extractions", "page_to")
    op.drop_column("extractions", "page_from")
    op.drop_column("extractions", "parts")
    op.drop_column("extractions", "part")
