"""Configure social channels and cross-post news articles."""

import json
import uuid
from typing import Any, List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.deps import get_current_user_id
from app.core.datetime_utils import to_utc_naive, utc_now
from app.db.database import database, engine, metadata
from app.models.socials import (
    PublishArticleRequest,
    PublishResultItem,
    SocialChannelCreate,
    SocialChannelRead,
    SocialChannelUpdate,
    social_channels_table,
    social_post_logs_table,
)
from app.services.socials import mask_credentials, publish_article_to_channels

metadata.create_all(bind=engine)

router = APIRouter(prefix="/socials", tags=["socials"])


def _row_to_read(row: dict[str, Any]) -> SocialChannelRead:
    creds_raw = row.get("credentials_json") or "{}"
    try:
        creds = json.loads(creds_raw) if isinstance(creds_raw, str) else creds_raw
    except Exception:
        creds = {}
    if not isinstance(creds, dict):
        creds = {}
    settings_raw = row.get("settings_json")
    settings: Optional[dict[str, Any]] = None
    if settings_raw:
        try:
            settings = json.loads(settings_raw) if isinstance(settings_raw, str) else settings_raw
        except Exception:
            settings = None
    return SocialChannelRead(
        id=str(row["id"]),
        name=str(row["name"]),
        provider=row["provider"],  # type: ignore[arg-type]
        enabled=bool(row.get("enabled")),
        auto_publish_on_news=bool(row.get("auto_publish_on_news")),
        credentials_masked=mask_credentials(creds),
        settings=settings,
        datecreated=row["datecreated"],
        createdby=row.get("createdby"),
        dateupdated=row.get("dateupdated"),
        updatedby=row.get("updatedby"),
    )


@router.get("/channels", response_model=List[SocialChannelRead])
async def list_social_channels(
    _user_id: str = Depends(get_current_user_id),
) -> List[SocialChannelRead]:
    rows = await database.fetch_all(
        social_channels_table.select()
        .where(social_channels_table.c.datedeleted.is_(None))
        .order_by(sa.asc(social_channels_table.c.name))
    )
    return [_row_to_read(dict(r)) for r in rows]


@router.post("/channels", response_model=SocialChannelRead, status_code=status.HTTP_201_CREATED)
async def create_social_channel(
    payload: SocialChannelCreate,
    user_id: str = Depends(get_current_user_id),
) -> SocialChannelRead:
    now = utc_now()
    channel_id = str(uuid.uuid4())
    await database.execute(
        social_channels_table.insert().values(
            id=channel_id,
            name=payload.name,
            provider=payload.provider,
            enabled=payload.enabled,
            auto_publish_on_news=payload.auto_publish_on_news,
            credentials_json=json.dumps(payload.credentials),
            settings_json=json.dumps(payload.settings) if payload.settings is not None else None,
            datecreated=to_utc_naive(now),
            createdby=user_id,
            dateupdated=to_utc_naive(now),
            updatedby=user_id,
        )
    )
    row = await database.fetch_one(social_channels_table.select().where(social_channels_table.c.id == channel_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Channel not created.")
    return _row_to_read(dict(row))


@router.patch("/channels/{channel_id}", response_model=SocialChannelRead)
async def update_social_channel(
    channel_id: str,
    payload: SocialChannelUpdate,
    user_id: str = Depends(get_current_user_id),
) -> SocialChannelRead:
    row = await database.fetch_one(
        social_channels_table.select().where(
            sa.and_(social_channels_table.c.id == channel_id, social_channels_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _row_to_read(dict(row))

    creds_json: Optional[str] = None
    if "credentials" in updates and updates["credentials"] is not None:
        creds_json = json.dumps(updates.pop("credentials"))
    settings_json_val: Optional[str] = None
    if "settings" in updates and updates["settings"] is not None:
        settings_json_val = json.dumps(updates.pop("settings"))

    db_updates: dict[str, Any] = {k: v for k, v in updates.items()}
    if creds_json is not None:
        db_updates["credentials_json"] = creds_json
    if settings_json_val is not None:
        db_updates["settings_json"] = settings_json_val

    db_updates["dateupdated"] = to_utc_naive(utc_now())
    db_updates["updatedby"] = user_id

    await database.execute(
        social_channels_table.update().where(social_channels_table.c.id == channel_id).values(**db_updates)
    )
    updated = await database.fetch_one(social_channels_table.select().where(social_channels_table.c.id == channel_id))
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Channel not updated.")
    return _row_to_read(dict(updated))


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_social_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> None:
    row = await database.fetch_one(
        social_channels_table.select().where(
            sa.and_(social_channels_table.c.id == channel_id, social_channels_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found.")
    now = utc_now()
    await database.execute(
        social_channels_table.update()
        .where(social_channels_table.c.id == channel_id)
        .values(
            datedeleted=to_utc_naive(now),
            dateupdated=to_utc_naive(now),
            updatedby=user_id,
        )
    )


@router.post("/publish-article", response_model=List[PublishResultItem])
async def publish_news_article_to_social(
    body: PublishArticleRequest,
    _user_id: str = Depends(get_current_user_id),
) -> List[PublishResultItem]:
    try:
        return await publish_article_to_channels(body.article_id, body.channel_ids)
    except ValueError as e:
        if str(e) == "Article not found":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/post-logs")
async def list_post_logs(
    article_id: Optional[str] = None,
    channel_id: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    _user_id: str = Depends(get_current_user_id),
) -> List[dict[str, Any]]:
    q = social_post_logs_table.select()
    conds = []
    if article_id:
        conds.append(social_post_logs_table.c.article_id == article_id)
    if channel_id:
        conds.append(social_post_logs_table.c.channel_id == channel_id)
    if conds:
        q = q.where(sa.and_(*conds))
    q = q.order_by(sa.desc(social_post_logs_table.c.datecreated)).limit(limit)
    rows = await database.fetch_all(q)
    out: List[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        out.append(
            {
                "id": d["id"],
                "channel_id": d["channel_id"],
                "article_id": d["article_id"],
                "success": d["success"],
                "http_status": d.get("http_status"),
                "detail": d.get("detail"),
                "datecreated": d["datecreated"],
            }
        )
    return out
