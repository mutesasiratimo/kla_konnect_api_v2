"""Remove deprecated file1–file5 from incidents (use incident_attachments).

Revision ID: 014
Revises: 013
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "014"
down_revision: Union[str, None] = "013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEGACY_FILES = ("file1", "file2", "file3", "file4", "file5")


def upgrade() -> None:
    # batch_alter_table: correct for SQLite (table rebuild); fine on Postgres too.
    with op.batch_alter_table("incidents") as batch_op:
        for col in _LEGACY_FILES:
            batch_op.drop_column(col)


def downgrade() -> None:
    with op.batch_alter_table("incidents") as batch_op:
        for col in _LEGACY_FILES:
            batch_op.add_column(sa.Column(col, sa.Text(), nullable=True))
