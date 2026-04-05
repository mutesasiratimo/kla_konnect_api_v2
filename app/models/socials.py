"""DB-backed social channel configuration for posting news to external networks."""

import datetime as dt
import uuid
from typing import Any, Literal, Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


SocialProvider = Literal["webhook", "facebook", "x", "linkedin"]

social_channels_table = sa.Table(
    "social_channels",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("provider", sa.String, nullable=False),
    sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
    sa.Column(
        "auto_publish_on_news",
        sa.Boolean,
        nullable=False,
        server_default=sa.text("false"),
    ),
    # JSON: provider-specific secrets (api keys, tokens, webhook URL, etc.)
    sa.Column("credentials_json", sa.Text, nullable=False, server_default=sa.text("'{}'")),
    # JSON: non-secret options (e.g. display name overrides)
    sa.Column("settings_json", sa.Text, nullable=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


social_post_logs_table = sa.Table(
    "social_post_logs",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("channel_id", sa.String, sa.ForeignKey("social_channels.id"), nullable=False),
    sa.Column("article_id", sa.String, sa.ForeignKey("news_articles.id"), nullable=False),
    sa.Column("success", sa.Boolean, nullable=False),
    sa.Column("http_status", sa.Integer, nullable=True),
    sa.Column("detail", sa.Text, nullable=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
)


class SocialChannelCreate(BaseModel):
    name: str
    provider: SocialProvider
    enabled: bool = True
    auto_publish_on_news: bool = False
    credentials: dict[str, Any] = Field(
        ...,
        description="Provider-specific secrets, e.g. webhook url+api_key, Facebook page token, X bearer token.",
    )
    settings: Optional[dict[str, Any]] = None


class SocialChannelRead(BaseModel):
    id: str
    name: str
    provider: SocialProvider
    enabled: bool
    auto_publish_on_news: bool
    credentials_masked: dict[str, Any]
    settings: Optional[dict[str, Any]] = None
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class SocialChannelUpdate(BaseModel):
    name: Optional[str] = None
    enabled: Optional[bool] = None
    auto_publish_on_news: Optional[bool] = None
    credentials: Optional[dict[str, Any]] = None
    settings: Optional[dict[str, Any]] = None


class PublishArticleRequest(BaseModel):
    article_id: str
    channel_ids: Optional[list[str]] = Field(
        None,
        description="If omitted or empty, all enabled channels are used.",
    )


class PublishResultItem(BaseModel):
    channel_id: str
    channel_name: str
    ok: bool
    detail: Optional[str] = None
    http_status: Optional[int] = None
