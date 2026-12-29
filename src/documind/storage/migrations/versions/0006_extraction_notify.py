"""Live list: every change to an extraction (new upload, queued -> running -> done, review,
delete) sends a NOTIFY on the `extraction_changes` channel, so the API can push it to open pages
(GET /v1/extractions/stream) instead of the pages asking every few seconds. A trigger catches
every writer (API, worker, admin commands) without each having to remember.

The payload is small JSON: {"id", "status", "op"}. Values never leave the database this way.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-02
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION notify_extraction_change() RETURNS trigger AS $$
        DECLARE
            row extractions;
        BEGIN
            IF TG_OP = 'DELETE' THEN row := OLD; ELSE row := NEW; END IF;
            PERFORM pg_notify(
                'extraction_changes',
                json_build_object('id', row.id, 'status', row.status, 'op', lower(TG_OP))::text
            );
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER extraction_changes
        AFTER INSERT OR UPDATE OR DELETE ON extractions
        FOR EACH ROW EXECUTE FUNCTION notify_extraction_change()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS extraction_changes ON extractions")
    op.execute("DROP FUNCTION IF EXISTS notify_extraction_change()")
