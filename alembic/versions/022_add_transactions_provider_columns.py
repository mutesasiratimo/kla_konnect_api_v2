"""Add provider and provider_reference to transactions for payment integrations.

Revision ID: 022
Revises: 020
Create Date: 2026-03-30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "022"
down_revision: Union[str, None] = "020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "transactions" not in tables:
        return
    op.execute(sa.text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS provider VARCHAR(32)"))
    op.execute(sa.text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS provider_reference VARCHAR(128)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_transactions_provider ON transactions (provider)"))
    op.execute(
        sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_transactions_provider_reference "
            "ON transactions (provider_reference) WHERE provider_reference IS NOT NULL"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "transactions" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(sa.text("DROP INDEX IF EXISTS ix_transactions_provider_reference"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_transactions_provider"))
    op.execute(sa.text("ALTER TABLE transactions DROP COLUMN IF EXISTS provider_reference"))
    op.execute(sa.text("ALTER TABLE transactions DROP COLUMN IF EXISTS provider"))
