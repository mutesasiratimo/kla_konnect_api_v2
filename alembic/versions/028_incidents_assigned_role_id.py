"""Add incidents.assigned_role_id FK to roles.

Revision ID: 028
Revises: 027
Create Date: 2026-04-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "028"
down_revision: Union[str, None] = "027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent: column + FK constraint if missing (Postgres).
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS assigned_role_id VARCHAR"))
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conname = 'incidents_assigned_role_id_fkey'
                ) THEN
                    ALTER TABLE incidents
                    ADD CONSTRAINT incidents_assigned_role_id_fkey
                    FOREIGN KEY (assigned_role_id) REFERENCES roles(id) ON DELETE SET NULL;
                END IF;
            END $$;
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE incidents DROP CONSTRAINT IF EXISTS incidents_assigned_role_id_fkey"
        )
    )
    op.execute(
        sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS assigned_role_id")
    )
