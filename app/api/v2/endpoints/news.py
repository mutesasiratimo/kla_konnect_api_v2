import uuid
import logging
from typing import List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status

from app.core.datetime_utils import to_utc_naive, utc_now
from app.db.database import database, engine, metadata
from app.models.news import (
    NewsArticleCreate,
    NewsArticleRead,
    NewsArticleUpdate,
    NewsCategoryCreate,
    NewsCategoryRead,
    NewsCategoryUpdate,
    news_articles_table,
    news_categories_table,
)
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.models.user import users_table
from app.services.notifications import send_fcm_v1_to_topic
from app.services.socials import publish_article_to_auto_channels


metadata.create_all(bind=engine)

router = APIRouter(prefix="/news", tags=["news"])

logger = logging.getLogger(__name__)


def _article_row_to_read(row: dict) -> NewsArticleRead:
    allowed = set(NewsArticleRead.model_fields)
    return NewsArticleRead(**{k: row[k] for k in row.keys() if k in allowed})


def _category_row_to_read(row: dict) -> NewsCategoryRead:
    allowed = set(NewsCategoryRead.model_fields)
    return NewsCategoryRead(**{k: row[k] for k in row.keys() if k in allowed})


@router.post("/categories", response_model=NewsCategoryRead, status_code=status.HTTP_201_CREATED)
async def create_news_category(payload: NewsCategoryCreate) -> NewsCategoryRead:
    now = utc_now()
    category_id = str(uuid.uuid4())
    await database.execute(
        news_categories_table.insert().values(
            id=category_id,
            name=payload.name,
            description=payload.description,
            datecreated=to_utc_naive(now),
            createdby="system",
            dateupdated=to_utc_naive(now),
            updatedby="system",
        )
    )

    row = await database.fetch_one(news_categories_table.select().where(news_categories_table.c.id == category_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Category not created.")
    return _category_row_to_read(dict(row))


@router.get("/categories", response_model=List[NewsCategoryRead])
async def list_news_categories() -> List[NewsCategoryRead]:
    rows = await database.fetch_all(
        news_categories_table.select().where(news_categories_table.c.datedeleted.is_(None))
    )
    return [_category_row_to_read(dict(r)) for r in rows]


@router.get("/categories/paginated", response_model=PaginatedResponse[NewsCategoryRead])
async def list_news_categories_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[NewsCategoryRead]:
    where_clause = news_categories_table.c.datedeleted.is_(None)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(news_categories_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        news_categories_table.select()
        .where(where_clause)
        .order_by(news_categories_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_category_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/categories/{category_id}", response_model=NewsCategoryRead)
async def get_news_category(category_id: str) -> NewsCategoryRead:
    row = await database.fetch_one(
        news_categories_table.select().where(
            sa.and_(
                news_categories_table.c.id == category_id,
                news_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return _category_row_to_read(dict(row))


@router.patch("/categories/{category_id}", response_model=NewsCategoryRead)
async def update_news_category(category_id: str, payload: NewsCategoryUpdate) -> NewsCategoryRead:
    row = await database.fetch_one(
        news_categories_table.select().where(
            sa.and_(
                news_categories_table.c.id == category_id,
                news_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _category_row_to_read(dict(row))

    updates["dateupdated"] = to_utc_naive(utc_now())
    updates["updatedby"] = "system"
    await database.execute(
        news_categories_table.update()
        .where(news_categories_table.c.id == category_id)
        .values(**updates)
    )

    updated = await database.fetch_one(news_categories_table.select().where(news_categories_table.c.id == category_id))
    return _category_row_to_read(dict(updated))  # type: ignore[arg-type]


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_news_category(category_id: str, hard: bool = False) -> None:
    row = await database.fetch_one(news_categories_table.select().where(news_categories_table.c.id == category_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    if hard:
        await database.execute(news_categories_table.delete().where(news_categories_table.c.id == category_id))
        return

    now = utc_now()
    await database.execute(
        news_categories_table.update()
        .where(news_categories_table.c.id == category_id)
        .values(datedeleted=to_utc_naive(now), updatedby="system", dateupdated=to_utc_naive(now))
    )


@router.post("/articles", response_model=NewsArticleRead, status_code=status.HTTP_201_CREATED)
async def create_news_article(
    payload: NewsArticleCreate,
    background_tasks: BackgroundTasks,
) -> NewsArticleRead:
    category = await database.fetch_one(
        news_categories_table.select().where(
            sa.and_(
                news_categories_table.c.id == payload.category_id,
                news_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")

    user = await database.fetch_one(
        users_table.select().where(sa.and_(users_table.c.id == payload.userid, users_table.c.datedeleted.is_(None)))
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown userid.")

    now = utc_now()
    article_id = str(uuid.uuid4())
    payload_dict = payload.model_dump()
    await database.execute(
        news_articles_table.insert().values(
            id=article_id,
            category_id=payload_dict["category_id"],
            title=payload_dict["title"],
            image=payload_dict.get("image"),
            body=payload_dict["body"],
            userid=payload_dict["userid"],
            url=payload_dict["url"],
            status=payload_dict.get("status", 0),
            datecreated=to_utc_naive(now),
            createdby="system",
            dateupdated=to_utc_naive(now),
            updatedby="system",
        )
    )

    row = await database.fetch_one(news_articles_table.select().where(news_articles_table.c.id == article_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Article not created.")
    article = _article_row_to_read(dict(row))

    # Publish news to FCM topic when status becomes "published" (=1).
    try:
        if int(article.status) == 1:
            category_name = str((dict(category).get("name") if category else None) or "News")
            ok = await send_fcm_v1_to_topic(
                "news-alerts",
                title="",
                body="",
                data={
                    "topic": "news-alerts",
                    "type": "news-alert",
                    "title": article.title,
                    "body": category_name,
                    "deeplink": "klakonnect://news",
                    "article_id": article.id,
                    "category_name": category_name,
                },
                include_notification=False,
            )
            if not ok:
                logger.warning("FCM topic news-alerts publish failed (article_id=%s)", article.id)
    except Exception as e:
        logger.warning("FCM topic news-alerts publish error: %s", e)

    if int(article.status) == 1:
        background_tasks.add_task(publish_article_to_auto_channels, article.id)

    return article


@router.get("/articles", response_model=List[NewsArticleRead])
async def list_news_articles(
    category_id: Optional[str] = None,
    status: Optional[int] = None,
) -> List[NewsArticleRead]:
    conditions = []
    if category_id:
        conditions.append(news_articles_table.c.category_id == category_id)

    if status is None:
        conditions.append(news_articles_table.c.status != 2)
    else:
        if status not in (0, 1, 2):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid status.")
        conditions.append(news_articles_table.c.status == status)

    q = news_articles_table.select()
    if conditions:
        q = q.where(sa.and_(*conditions))

    rows = await database.fetch_all(q)
    return [_article_row_to_read(dict(r)) for r in rows]


@router.get("/articles/paginated", response_model=PaginatedResponse[NewsArticleRead])
async def list_news_articles_paginated(
    category_id: Optional[str] = None,
    status_filter: Optional[int] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[NewsArticleRead]:
    conditions = []
    if category_id:
        conditions.append(news_articles_table.c.category_id == category_id)

    if status_filter is None:
        conditions.append(news_articles_table.c.status != 2)
    else:
        if status_filter not in (0, 1, 2):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid status.")
        conditions.append(news_articles_table.c.status == status_filter)

    where_clause = sa.and_(*conditions) if conditions else sa.true()
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(news_articles_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        news_articles_table.select()
        .where(where_clause)
        .order_by(news_articles_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_article_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/articles/{article_id}", response_model=NewsArticleRead)
async def get_news_article(article_id: str) -> NewsArticleRead:
    row = await database.fetch_one(
        news_articles_table.select().where(
            sa.and_(
                news_articles_table.c.id == article_id,
                news_articles_table.c.status != 2,
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found.")
    return _article_row_to_read(dict(row))


@router.patch("/articles/{article_id}", response_model=NewsArticleRead)
async def update_news_article(
    article_id: str,
    payload: NewsArticleUpdate,
    background_tasks: BackgroundTasks,
) -> NewsArticleRead:
    row = await database.fetch_one(
        news_articles_table.select().where(
            sa.and_(
                news_articles_table.c.id == article_id,
                news_articles_table.c.status != 2,
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found.")

    prev_status = int(row["status"] or 0)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _article_row_to_read(dict(row))

    updates["dateupdated"] = to_utc_naive(utc_now())
    updates["updatedby"] = "system"

    await database.execute(
        news_articles_table.update()
        .where(news_articles_table.c.id == article_id)
        .values(**updates)
    )

    updated = await database.fetch_one(news_articles_table.select().where(news_articles_table.c.id == article_id))
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Article not updated.")
    article = _article_row_to_read(dict(updated))
    new_status = int(article.status) if article.status is not None else 0

    # Broadcast to topic when it transitions into "published" (=1).
    try:
        if new_status == 1 and prev_status != 1:
            # Best-effort category name; article already has category_id.
            cat = await database.fetch_one(news_categories_table.select().where(news_categories_table.c.id == article.category_id))
            category_name = str((dict(cat).get("name") if cat else None) or "News")
            ok = await send_fcm_v1_to_topic(
                "news-alerts",
                title="",
                body="",
                data={
                    "topic": "news-alerts",
                    "type": "news-alert",
                    "title": article.title,
                    "body": category_name,
                    "deeplink": "klakonnect://news",
                    "article_id": article.id,
                    "category_name": category_name,
                },
                include_notification=False,
            )
            if not ok:
                logger.warning("FCM topic news-alerts publish failed (article_id=%s)", article.id)
    except Exception as e:
        logger.warning("FCM topic news-alerts publish error: %s", e)

    if new_status == 1 and prev_status != 1:
        background_tasks.add_task(publish_article_to_auto_channels, article.id)

    return article


@router.delete("/articles/{article_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_news_article(article_id: str, hard: bool = False) -> None:
    row = await database.fetch_one(news_articles_table.select().where(news_articles_table.c.id == article_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found.")

    if hard:
        await database.execute(news_articles_table.delete().where(news_articles_table.c.id == article_id))
        return

    now = utc_now()
    await database.execute(
        news_articles_table.update()
        .where(news_articles_table.c.id == article_id)
        .values(status=2, updatedby="system", dateupdated=to_utc_naive(now))
    )

