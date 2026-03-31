"""Add wallets/transactions modules and trip payment fields.

Revision ID: 017
Revises: a3f7c1d84e02
Create Date: 2026-03-27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "017"
down_revision: Union[str, None] = "a3f7c1d84e02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("trips") as batch_op:
        batch_op.add_column(sa.Column("estimate_cost", sa.Numeric(precision=12, scale=2), nullable=True))
        batch_op.add_column(sa.Column("payment_method", sa.String(length=30), nullable=True))

    op.create_table(
        "wallets",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("balance", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="UGX"),
        sa.Column("status", sa.String(), nullable=False, server_default="1"),
        sa.Column("datecreated", sa.DateTime(), nullable=False),
        sa.Column("createdby", sa.String(), nullable=True),
        sa.Column("dateupdated", sa.DateTime(), nullable=True),
        sa.Column("updatedby", sa.String(), nullable=True),
        sa.Column("datedeleted", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_wallets_user_id", "wallets", ["user_id"])

    op.create_table(
        "transactions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("wallet_id", sa.String(), nullable=True),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("trip_id", sa.String(), nullable=True),
        sa.Column("type", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="UGX"),
        sa.Column("payment_method", sa.String(length=30), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("reference", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("datecreated", sa.DateTime(), nullable=False),
        sa.Column("createdby", sa.String(), nullable=True),
        sa.Column("dateupdated", sa.DateTime(), nullable=True),
        sa.Column("updatedby", sa.String(), nullable=True),
        sa.Column("datedeleted", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["wallet_id"], ["wallets.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
    )
    op.create_index("ix_transactions_wallet_id", "transactions", ["wallet_id"])
    op.create_index("ix_transactions_user_id", "transactions", ["user_id"])
    op.create_index("ix_transactions_trip_id", "transactions", ["trip_id"])


def downgrade() -> None:
    op.drop_index("ix_transactions_trip_id", table_name="transactions")
    op.drop_index("ix_transactions_user_id", table_name="transactions")
    op.drop_index("ix_transactions_wallet_id", table_name="transactions")
    op.drop_table("transactions")

    op.drop_index("ix_wallets_user_id", table_name="wallets")
    op.drop_table("wallets")

    with op.batch_alter_table("trips") as batch_op:
        batch_op.drop_column("payment_method")
        batch_op.drop_column("estimate_cost")
