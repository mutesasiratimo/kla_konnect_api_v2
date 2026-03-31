import datetime as dt
import uuid
from typing import Literal, Optional

import sqlalchemy as sa
from pydantic import BaseModel

from app.db.database import metadata


news_categories_table = sa.Table(
    "news_categories",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("description", sa.String, nullable=True),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


ArticleStatus = Literal[0, 1, 2]  # 0=draft, 1=published, 2=archived

news_articles_table = sa.Table(
    "news_articles",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("category_id", sa.String, sa.ForeignKey("news_categories.id"), nullable=False),
    sa.Column("title", sa.String, nullable=False),
    sa.Column("image", sa.String, nullable=True),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("userid", sa.String, sa.ForeignKey("users.id"), nullable=False),
    # Important: url is stored directly on the article row
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("status", sa.Integer, nullable=False, server_default=sa.text("0")),
    # Audit fields (exactly 4 fields requested)
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
)


class NewsCategoryBase(BaseModel):
    name: str
    description: Optional[str] = None


class NewsCategoryCreate(NewsCategoryBase):
    pass


class NewsCategoryRead(NewsCategoryBase):
    id: str

    class Config:
        from_attributes = True


class NewsCategoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class NewsArticleBase(BaseModel):
    category_id: str
    title: str
    image: Optional[str] = None
    body: str
    userid: str
    status: ArticleStatus = 0
    url: str


class NewsArticleCreate(NewsArticleBase):
    pass


class NewsArticleRead(NewsArticleBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class NewsArticleUpdate(BaseModel):
    category_id: Optional[str] = None
    title: Optional[str] = None
    image: Optional[str] = None
    body: Optional[str] = None
    userid: Optional[str] = None
    status: Optional[ArticleStatus] = None
    url: Optional[str] = None

