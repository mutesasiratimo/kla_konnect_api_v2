"""Add incident_categories and incidents tables (KLA Connect parity).

Revision ID: 010
Revises: 009
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS incident_categories (
                id VARCHAR NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                image VARCHAR,
                description VARCHAR,
                autoapprove BOOLEAN NOT NULL DEFAULT false,
                doesexpire BOOLEAN NOT NULL DEFAULT false,
                hourstoexpire INTEGER,
                parent_category_id VARCHAR REFERENCES incident_categories(id) ON DELETE SET NULL,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                createdby VARCHAR,
                dateupdated TIMESTAMP WITHOUT TIME ZONE,
                updatedby VARCHAR,
                status VARCHAR
            )
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id VARCHAR NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                description VARCHAR,
                isemergency BOOLEAN NOT NULL DEFAULT false,
                iscityreport BOOLEAN NOT NULL DEFAULT false,
                incident_category_id VARCHAR NOT NULL REFERENCES incident_categories(id),
                address VARCHAR,
                addresslat DOUBLE PRECISION,
                addresslong DOUBLE PRECISION,
                file1 TEXT,
                file2 TEXT,
                file3 TEXT,
                file4 TEXT,
                file5 TEXT,
                upvotes INTEGER NOT NULL DEFAULT 0,
                cause VARCHAR,
                fulldisruption BOOLEAN DEFAULT false,
                startdate TIMESTAMP WITHOUT TIME ZONE,
                enddate TIMESTAMP WITHOUT TIME ZONE,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                createdby VARCHAR REFERENCES users(id),
                dateupdated TIMESTAMP WITHOUT TIME ZONE,
                updatedby VARCHAR,
                status VARCHAR
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS incidents"))
    op.execute(sa.text("DROP TABLE IF EXISTS incident_categories"))
