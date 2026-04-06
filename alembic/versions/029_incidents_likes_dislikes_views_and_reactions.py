"""Add incident reactions (like/dislike) and view/engagement counters.

Revision ID: 029
Revises: 028
Create Date: 2026-04-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "029"
down_revision: Union[str, None] = "028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Counters: add if missing (safe to re-run).
    op.execute(
        sa.text(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS likes_count INTEGER NOT NULL DEFAULT 0"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS dislikes_count INTEGER NOT NULL DEFAULT 0"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS views_count INTEGER NOT NULL DEFAULT 0"
        )
    )

    # incident_reactions: this table may already exist if the migration partially ran.
    # Only create it when it's missing.
    bind = op.get_bind()
    row = bind.execute(
        sa.text("SELECT to_regclass('public.incident_reactions') IS NOT NULL")
    ).fetchone()
    exists = bool(row[0]) if row else False

    if not exists:
        op.create_table(
            "incident_reactions",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column(
                "incident_id",
                sa.String(),
                sa.ForeignKey("incidents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                sa.String(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("reaction", sa.String(), nullable=False),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.UniqueConstraint(
                "incident_id", "user_id", name="uq_incident_reactions_incident_user"
            ),
        )

    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_incident_reactions_incident_id "
            "ON incident_reactions (incident_id)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_incident_reactions_user_id "
            "ON incident_reactions (user_id)"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_incident_reactions_user_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_incident_reactions_incident_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS incident_reactions"))

    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS views_count"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS dislikes_count"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS likes_count"))

