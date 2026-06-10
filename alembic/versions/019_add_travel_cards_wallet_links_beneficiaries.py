"""Travel cards, wallet M2M links, commute beneficiaries.

Revision ID: 019
Revises: 018
Create Date: 2026-03-27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "019"
down_revision: Union[str, None] = "018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "travel_cards" not in tables:
        op.create_table(
            "travel_cards",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("holder_user_id", sa.String(), nullable=False),
            sa.Column("label", sa.String(), nullable=True),
            sa.Column("masked_last_four", sa.String(length=4), nullable=True),
            sa.Column("status", sa.String(), nullable=False, server_default="1"),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["holder_user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_travel_cards_holder_user_id ON travel_cards (holder_user_id)"
        )
    )

    if "wallets" in tables:
        if "wallet_travel_cards" not in tables:
            op.create_table(
                "wallet_travel_cards",
                sa.Column("id", sa.String(), nullable=False),
                sa.Column("wallet_id", sa.String(), nullable=False),
                sa.Column("travel_card_id", sa.String(), nullable=False),
                sa.Column("datecreated", sa.DateTime(), nullable=False),
                sa.ForeignKeyConstraint(["wallet_id"], ["wallets.id"], ondelete="CASCADE"),
                sa.ForeignKeyConstraint(["travel_card_id"], ["travel_cards.id"], ondelete="CASCADE"),
                sa.PrimaryKeyConstraint("id"),
                sa.UniqueConstraint("wallet_id", "travel_card_id", name="uq_wallet_travel_card"),
            )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_wallet_travel_cards_wallet_id ON wallet_travel_cards (wallet_id)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_wallet_travel_cards_travel_card_id ON wallet_travel_cards (travel_card_id)"
            )
        )

        if "commute_beneficiaries" not in tables:
            op.create_table(
                "commute_beneficiaries",
                sa.Column("id", sa.String(), nullable=False),
                sa.Column("sponsor_wallet_id", sa.String(), nullable=False),
                sa.Column("beneficiary_user_id", sa.String(), nullable=False),
                sa.Column("beneficiary_wallet_id", sa.String(), nullable=False),
                sa.Column("nickname", sa.String(), nullable=True),
                sa.Column("status", sa.String(), nullable=False, server_default="1"),
                sa.Column("datecreated", sa.DateTime(), nullable=False),
                sa.Column("createdby", sa.String(), nullable=True),
                sa.Column("dateupdated", sa.DateTime(), nullable=True),
                sa.Column("updatedby", sa.String(), nullable=True),
                sa.Column("datedeleted", sa.DateTime(), nullable=True),
                sa.ForeignKeyConstraint(["beneficiary_user_id"], ["users.id"]),
                sa.ForeignKeyConstraint(["beneficiary_wallet_id"], ["wallets.id"]),
                sa.ForeignKeyConstraint(["sponsor_wallet_id"], ["wallets.id"]),
                sa.PrimaryKeyConstraint("id"),
                sa.UniqueConstraint(
                    "sponsor_wallet_id", "beneficiary_user_id", name="uq_sponsor_beneficiary_user"
                ),
            )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_commute_beneficiaries_sponsor_wallet_id "
                "ON commute_beneficiaries (sponsor_wallet_id)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_commute_beneficiaries_beneficiary_user_id "
                "ON commute_beneficiaries (beneficiary_user_id)"
            )
        )


def downgrade() -> None:
    op.execute(
        sa.text("DROP INDEX IF EXISTS ix_commute_beneficiaries_beneficiary_user_id")
    )
    op.execute(
        sa.text("DROP INDEX IF EXISTS ix_commute_beneficiaries_sponsor_wallet_id")
    )
    op.execute(sa.text("DROP TABLE IF EXISTS commute_beneficiaries"))

    op.execute(sa.text("DROP INDEX IF EXISTS ix_wallet_travel_cards_travel_card_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_wallet_travel_cards_wallet_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS wallet_travel_cards"))

    op.execute(sa.text("DROP INDEX IF EXISTS ix_travel_cards_holder_user_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS travel_cards"))
