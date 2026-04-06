"""Add news module tables (categories + articles).

Revision ID: 009
Revises: 008
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS news_categories (
                id VARCHAR NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                description VARCHAR,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                createdby VARCHAR,
                dateupdated TIMESTAMP WITHOUT TIME ZONE,
                updatedby VARCHAR,
                datedeleted TIMESTAMP WITHOUT TIME ZONE
            )
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS news_articles (
                id VARCHAR NOT NULL PRIMARY KEY,
                category_id VARCHAR NOT NULL REFERENCES news_categories(id),
                title VARCHAR NOT NULL,
                image VARCHAR,
                body TEXT NOT NULL,
                userid VARCHAR NOT NULL REFERENCES users(id),
                url TEXT NOT NULL,
                status INTEGER NOT NULL DEFAULT 0,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                createdby VARCHAR,
                dateupdated TIMESTAMP WITHOUT TIME ZONE,
                updatedby VARCHAR
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS news_articles"))
    op.execute(sa.text("DROP TABLE IF EXISTS news_categories"))

