"""Add user firstname, lastothernames, id_type, id_number.

Revision ID: 002
Revises: 001
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("firstname", sa.String(), nullable=True))
    op.add_column("users", sa.Column("lastothernames", sa.String(), nullable=True))
    op.add_column("users", sa.Column("id_type", sa.String(), nullable=True))
    op.add_column("users", sa.Column("id_number", sa.String(), nullable=True))
    op.add_column("users", sa.Column("fcm_token", sa.String(), nullable=True))
    op.create_index(op.f("ix_users_id_number"), "users", ["id_number"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_users_id_number"), table_name="users")
    op.drop_column("users", "fcm_token")
    op.drop_column("users", "id_number")
    op.drop_column("users", "id_type")
    op.drop_column("users", "lastothernames")
    op.drop_column("users", "firstname")
