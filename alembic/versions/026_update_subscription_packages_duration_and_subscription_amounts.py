"""Update package duration type and subscription payment fields.

Revision ID: 026
Revises: 025
Create Date: 2026-03-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "026"
down_revision: Union[str, None] = "025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'subscription_packages'
                      AND column_name = 'duration'
                      AND udt_name NOT IN ('varchar', 'text', 'bpchar')
                ) THEN
                    ALTER TABLE subscription_packages
                    ALTER COLUMN duration TYPE VARCHAR
                    USING duration::text;
                END IF;
            END $$;
            """
        )
    )
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "revenue_subscriptions" not in tables:
        return

    op.execute(
        sa.text(
            """
            ALTER TABLE revenue_subscriptions
            ADD COLUMN IF NOT EXISTS package_id VARCHAR
            """
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE revenue_subscriptions
            ADD COLUMN IF NOT EXISTS amount_paid DOUBLE PRECISION NOT NULL DEFAULT 0
            """
        )
    )
    if "subscription_packages" in tables:
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint
                        WHERE conname = 'fk_revenue_subscriptions_package_id_subscription_packages'
                    ) THEN
                        ALTER TABLE revenue_subscriptions
                        ADD CONSTRAINT fk_revenue_subscriptions_package_id_subscription_packages
                        FOREIGN KEY (package_id) REFERENCES subscription_packages(id);
                    END IF;
                END $$;
                """
            )
        )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_revenue_subscriptions_package_id ON revenue_subscriptions (package_id)"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "revenue_subscriptions" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(sa.text("DROP INDEX IF EXISTS ix_revenue_subscriptions_package_id"))
    op.execute(
        sa.text(
            """
            ALTER TABLE revenue_subscriptions
            DROP CONSTRAINT IF EXISTS fk_revenue_subscriptions_package_id_subscription_packages
            """
        )
    )
    op.execute(sa.text("ALTER TABLE revenue_subscriptions DROP COLUMN IF EXISTS amount_paid"))
    op.execute(sa.text("ALTER TABLE revenue_subscriptions DROP COLUMN IF EXISTS package_id"))
