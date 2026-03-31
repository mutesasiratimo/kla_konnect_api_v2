"""Add DB-backed role permissions and user_roles mapping.

Revision ID: 024
Revises: 023
Create Date: 2026-03-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "024"
down_revision: Union[str, None] = "023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CITIZEN_PERMISSIONS = [
    "users:register",
    "users:login",
    "users:verify_registration",
    "users:reset_password",
    "locations:create",
    "locations:read",
    "locations:update",
    "locations:delete",
    "locations:search",
    "revenue_subcategories:read",
    "revenue_streams:create",
    "revenue_streams:read",
    "revenue_streams:update",
    "revenue_streams:onboard",
    "stages:read",
    "stages:search",
    "trips:read",
    "commute_travel_cards:read",
    "commute_travel_cards:update",
    "commute_beneficiaries:create",
    "commute_beneficiaries:read",
    "commute_beneficiaries:update",
    "wallet:read",
    "wallet:write",
    "wallet:create",
    "wallet:update",
    "wallet:topup",
    "wallet:deduct",
    "wallet:adjust",
    "transactions:create",
    "transactions:read",
    "route_charts:read",
    "payment_integrations:collect",
    "payment_integrations:send",
    "payment_integrations:transactions_read",
    "payment_integrations:webhook",
    "payment_integrations:validate_phone",
    "incident_categories:read",
    "incidents:create",
    "incidents:read",
    "news_articles:read",
    "notifications:email",
    "notifications:sms",
    "notifications:fcm",
    "uploads:create",
    "uploads:read",
    "uploads:delete",
]


def _json_array_literal(values: list[str]) -> str:
    # Build a SQL-safe JSON array literal with single quotes escaped.
    body = ",".join('"%s"' % v.replace('"', '\\"') for v in values)
    return f"'[{body}]'"


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE roles ADD COLUMN IF NOT EXISTS permissions JSONB NOT NULL DEFAULT '[]'::jsonb"))
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "user_roles" not in tables:
        op.create_table(
            "user_roles",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("role_id", sa.String(), nullable=False),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["role_id"], ["roles.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", name="uq_user_roles_user_id"),
        )
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_user_roles_user_id ON user_roles (user_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_user_roles_role_id ON user_roles (role_id)"))

    citizen_perms_sql = _json_array_literal(CITIZEN_PERMISSIONS)
    op.execute(
        sa.text(
            f"""
            INSERT INTO roles (id, name, description, permissions, is_system, datecreated, createdby, dateupdated, updatedby)
            VALUES (
                'citizen',
                'Citizen',
                'Default citizen role with day-to-day app access.',
                {citizen_perms_sql}::jsonb,
                true,
                NOW(),
                'system',
                NOW(),
                'system'
            )
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                description = EXCLUDED.description,
                permissions = EXCLUDED.permissions,
                is_system = true,
                dateupdated = NOW(),
                updatedby = 'system'
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO roles (id, name, description, permissions, is_system, datecreated, createdby, dateupdated, updatedby)
            VALUES (
                'superadmin',
                'Super Administrator',
                'Full system access.',
                '["all"]'::jsonb,
                true,
                NOW(),
                'system',
                NOW(),
                'system'
            )
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                description = EXCLUDED.description,
                permissions = EXCLUDED.permissions,
                is_system = true,
                dateupdated = NOW(),
                updatedby = 'system'
            """
        )
    )

    # Ensure every user has a role_id fallback and one user_roles row.
    op.execute(sa.text("UPDATE users SET role_id = 'citizen' WHERE role_id IS NULL"))
    op.execute(
        sa.text(
            """
            INSERT INTO user_roles (id, user_id, role_id, datecreated, createdby, dateupdated, updatedby)
            SELECT
                md5(random()::text || clock_timestamp()::text),
                u.id,
                COALESCE(u.role_id, 'citizen'),
                NOW(),
                'system',
                NOW(),
                'system'
            FROM users u
            WHERE NOT EXISTS (
                SELECT 1 FROM user_roles ur WHERE ur.user_id = u.id
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_user_roles_role_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_user_roles_user_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS user_roles"))
    op.execute(sa.text("ALTER TABLE roles DROP COLUMN IF EXISTS permissions"))
