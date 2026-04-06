"""Incidents: decibels, soft-delete, idempotency key, attachments, indexes.

Revision ID: 011
Revises: 010
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "011"
down_revision: Union[str, None] = "010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS decibels DOUBLE PRECISION"))
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS datedeleted TIMESTAMP WITHOUT TIME ZONE"))
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS client_request_id VARCHAR"))

    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS incident_attachments (
                id VARCHAR NOT NULL PRIMARY KEY,
                incident_id VARCHAR NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
                url TEXT NOT NULL,
                mime_type VARCHAR,
                sort_order INTEGER NOT NULL DEFAULT 0,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                createdby VARCHAR
            )
            """
        )
    )

    # Partial unique: idempotency key only when set (SQLite + Postgres compatible SQL)
    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_incidents_client_request_id
            ON incidents(client_request_id)
            WHERE client_request_id IS NOT NULL
            """
        )
    )

    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_status_date ON incidents(status, datecreated)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_category_date ON incidents(incident_category_id, datecreated)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_datedeleted ON incidents(datedeleted)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_lat_lng ON incidents(addresslat, addresslong)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incident_attachments_incident ON incident_attachments(incident_id)"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incident_attachments_incident"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_lat_lng"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_datedeleted"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_category_date"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_status_date"))
    op.execute(sa.text("DROP INDEX IF EXISTS uq_incidents_client_request_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS incident_attachments"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS client_request_id"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS datedeleted"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS decibels"))
