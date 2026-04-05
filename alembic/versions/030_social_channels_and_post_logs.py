"""Social channels + post logs for news cross-posting.

Revision ID: 030
Revises: 029
Create Date: 2026-04-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "030"
down_revision: Union[str, None] = "029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS social_channels (
                id VARCHAR NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                provider VARCHAR NOT NULL,
                enabled BOOLEAN NOT NULL DEFAULT true,
                auto_publish_on_news BOOLEAN NOT NULL DEFAULT false,
                credentials_json TEXT NOT NULL DEFAULT '{}',
                settings_json TEXT,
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
            CREATE TABLE IF NOT EXISTS social_post_logs (
                id VARCHAR NOT NULL PRIMARY KEY,
                channel_id VARCHAR NOT NULL REFERENCES social_channels(id),
                article_id VARCHAR NOT NULL REFERENCES news_articles(id),
                success BOOLEAN NOT NULL,
                http_status INTEGER,
                detail TEXT,
                datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL
            )
            """
        )
    )
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_social_post_logs_article ON social_post_logs(article_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_social_post_logs_channel ON social_post_logs(channel_id)"))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS social_post_logs"))
    op.execute(sa.text("DROP TABLE IF EXISTS social_channels"))
