"""Add user attachment and permit columns (photo, id_attachment, permit_attachment, has_permit, permit_expiry_date, permit_no).

Revision ID: 001
Revises:
Create Date: 2025-03-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("photo", sa.String(), nullable=True))
    op.add_column("users", sa.Column("id_attachment", sa.String(), nullable=True))
    op.add_column("users", sa.Column("permit_attachment", sa.String(), nullable=True))
    op.add_column("users", sa.Column("has_permit", sa.String(), nullable=True))
    op.add_column("users", sa.Column("permit_expiry_date", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("permit_no", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "permit_no")
    op.drop_column("users", "permit_expiry_date")
    op.drop_column("users", "has_permit")
    op.drop_column("users", "permit_attachment")
    op.drop_column("users", "id_attachment")
    op.drop_column("users", "photo")
