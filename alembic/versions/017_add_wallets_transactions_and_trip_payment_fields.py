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
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "trips" in tables:
        op.execute(
            sa.text(
                "ALTER TABLE trips ADD COLUMN IF NOT EXISTS estimate_cost NUMERIC(12,2)"
            )
        )
        op.execute(
            sa.text("ALTER TABLE trips ADD COLUMN IF NOT EXISTS payment_method VARCHAR(30)")
        )

    if "wallets" not in tables:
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
    op.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_wallets_user_id ON wallets (user_id)")
    )

    if "transactions" not in tables:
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
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_transactions_wallet_id ON transactions (wallet_id)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_transactions_user_id ON transactions (user_id)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_transactions_trip_id ON transactions (trip_id)"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    op.execute(sa.text("DROP INDEX IF EXISTS ix_transactions_trip_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_transactions_user_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_transactions_wallet_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS transactions"))

    op.execute(sa.text("DROP INDEX IF EXISTS ix_wallets_user_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS wallets"))

    if "trips" in tables:
        op.execute(sa.text("ALTER TABLE trips DROP COLUMN IF EXISTS payment_method"))
        op.execute(sa.text("ALTER TABLE trips DROP COLUMN IF EXISTS estimate_cost"))
