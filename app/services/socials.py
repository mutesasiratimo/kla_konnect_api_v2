"""Post news articles to configured social channels (webhook, Facebook Page, X, LinkedIn)."""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, Optional

import httpx
import sqlalchemy as sa

from app.core.config import get_settings
from app.db.database import database
from app.models.news import news_articles_table
from app.models.socials import (
    PublishResultItem,
    social_channels_table,
    social_post_logs_table,
)

logger = logging.getLogger(__name__)

_SENSITIVE_SUBSTRINGS = ("key", "token", "secret", "password", "auth")


def mask_credentials(creds: dict[str, Any]) -> dict[str, Any]:
    """Hide secret values in API responses (last 4 chars preserved when string)."""
    out: dict[str, Any] = {}
    for k, v in creds.items():
        lk = k.lower()
        sensitive = any(s in lk for s in _SENSITIVE_SUBSTRINGS)
        if sensitive and isinstance(v, str):
            out[k] = f"***{v[-4:]}" if len(v) > 4 else "***"
        elif isinstance(v, dict):
            out[k] = mask_credentials(v)
        else:
            out[k] = v
    return out


def _parse_json_field(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _excerpt_plain(body: str, max_len: int = 280) -> str:
    plain = re.sub(r"<[^>]+>", " ", body or "")
    plain = " ".join(plain.split())
    if len(plain) <= max_len:
        return plain
    return plain[: max_len - 1] + "…"


async def _log_post(
    channel_id: str,
    article_id: str,
    success: bool,
    http_status: Optional[int],
    detail: Optional[str],
) -> None:
    await database.execute(
        social_post_logs_table.insert().values(
            id=str(uuid.uuid4()),
            channel_id=channel_id,
            article_id=article_id,
            success=success,
            http_status=http_status,
            detail=(detail or "")[:8000] if detail else None,
        )
    )


async def _send_webhook(
    creds: dict[str, Any],
    payload: dict[str, Any],
) -> tuple[int, str]:
    url = creds.get("url") or creds.get("webhook_url")
    if not url or not isinstance(url, str):
        raise ValueError("webhook credentials require 'url' or 'webhook_url'")
    headers = dict(creds.get("headers") or {})
    api_key = creds.get("api_key")
    if api_key and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.post(url, json=payload, headers=headers)
        return r.status_code, r.text[:4000]


async def _send_facebook(creds: dict[str, Any], message: str, link: str) -> tuple[int, str]:
    page_id = creds.get("page_id")
    token = creds.get("page_access_token")
    if not page_id or not token:
        raise ValueError("facebook credentials require 'page_id' and 'page_access_token'")
    params = {
        "message": message,
        "link": link,
        "access_token": token,
    }
    url = f"https://graph.facebook.com/v19.0/{page_id}/feed"
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.post(url, params=params)
        return r.status_code, r.text[:4000]


async def _send_x(creds: dict[str, Any], text: str) -> tuple[int, str]:
    """X/Twitter API v2 — requires a user-context OAuth2 bearer (or compatible access token)."""
    bearer = creds.get("bearer_token") or creds.get("access_token")
    if not bearer:
        raise ValueError("x credentials require 'bearer_token' or 'access_token'")
    if len(text) > 280:
        text = text[:277] + "…"
    headers = {"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"}
    body = {"text": text}
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.post("https://api.twitter.com/2/tweets", headers=headers, json=body)
        return r.status_code, r.text[:4000]


async def _send_linkedin(creds: dict[str, Any], title: str, text: str, link: str) -> tuple[int, str]:
    """Minimal LinkedIn UGC share (member author)."""
    token = creds.get("access_token")
    author = creds.get("author_urn")  # e.g. urn:li:person:xxx
    if not token or not author:
        raise ValueError("linkedin credentials require 'access_token' and 'author_urn' (urn:li:person:…)")
    commentary = f"{title}\n\n{_excerpt_plain(text, 200)}\n\n{link}"
    payload = {
        "author": author,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": commentary[:3000]},
                "shareMediaCategory": "ARTICLE",
                "media": [
                    {
                        "status": "READY",
                        "originalUrl": link,
                        "title": {"text": title[:200]},
                    }
                ],
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        r = await client.post(
            "https://api.linkedin.com/v2/ugcPosts",
            headers=headers,
            json=payload,
        )
        return r.status_code, r.text[:4000]


async def publish_article_payload(
    *,
    channel_id: str,
    channel_name: str,
    provider: str,
    credentials: dict[str, Any],
    article: dict[str, Any],
) -> PublishResultItem:
    """Send one article to one channel; write social_post_logs row."""
    aid = str(article.get("id") or "")
    title = str(article.get("title") or "")
    url = str(article.get("url") or "")
    body = str(article.get("body") or "")
    image = article.get("image")
    excerpt = _excerpt_plain(body, 400)

    try:
        if provider == "webhook":
            payload = {
                "event": "news_article",
                "article": {
                    "id": aid,
                    "title": title,
                    "url": url,
                    "body": body,
                    "image": image,
                },
            }
            status_code, body_text = await _send_webhook(credentials, payload)
            ok = 200 <= status_code < 300
            await _log_post(channel_id, aid, ok, status_code, body_text if not ok else None)
            return PublishResultItem(
                channel_id=channel_id,
                channel_name=channel_name,
                ok=ok,
                detail=None if ok else body_text[:500],
                http_status=status_code,
            )

        if provider == "facebook":
            message = f"{title}\n\n{excerpt}"
            status_code, body_text = await _send_facebook(credentials, message, url)
            ok = 200 <= status_code < 300
            try:
                ej = json.loads(body_text)
                if isinstance(ej, dict) and ej.get("error"):
                    ok = False
            except Exception:
                if '"error"' in body_text.lower():
                    ok = False
            await _log_post(channel_id, aid, ok, status_code, body_text if not ok else None)
            return PublishResultItem(
                channel_id=channel_id,
                channel_name=channel_name,
                ok=ok,
                detail=None if ok else body_text[:500],
                http_status=status_code,
            )

        if provider == "x":
            line = f"{title}\n{url}"
            if len(line) > 280:
                line = f"{title[:200]}…\n{url}"
            status_code, body_text = await _send_x(credentials, line)
            ok = 200 <= status_code < 300
            await _log_post(channel_id, aid, ok, status_code, body_text if not ok else None)
            return PublishResultItem(
                channel_id=channel_id,
                channel_name=channel_name,
                ok=ok,
                detail=None if ok else body_text[:500],
                http_status=status_code,
            )

        if provider == "linkedin":
            status_code, body_text = await _send_linkedin(credentials, title, body, url)
            ok = 200 <= status_code < 300
            await _log_post(channel_id, aid, ok, status_code, body_text if not ok else None)
            return PublishResultItem(
                channel_id=channel_id,
                channel_name=channel_name,
                ok=ok,
                detail=None if ok else body_text[:500],
                http_status=status_code,
            )

        await _log_post(channel_id, aid, False, None, f"unknown provider: {provider}")
        return PublishResultItem(
            channel_id=channel_id,
            channel_name=channel_name,
            ok=False,
            detail=f"Unknown provider: {provider}",
        )
    except Exception as e:
        logger.warning("Social publish failed channel=%s article=%s: %s", channel_id, aid, e)
        await _log_post(channel_id, aid, False, None, str(e))
        return PublishResultItem(
            channel_id=channel_id,
            channel_name=channel_name,
            ok=False,
            detail=str(e)[:500],
        )


async def fetch_article(article_id: str) -> Optional[dict[str, Any]]:
    row = await database.fetch_one(
        news_articles_table.select().where(news_articles_table.c.id == article_id)
    )
    return dict(row) if row else None


async def publish_article_to_channels(
    article_id: str,
    channel_ids: Optional[list[str]],
) -> list[PublishResultItem]:
    """Publish a news article to selected (or all enabled) channels."""
    article = await fetch_article(article_id)
    if not article:
        raise ValueError("Article not found")

    q = social_channels_table.select().where(
        sa.and_(
            social_channels_table.c.datedeleted.is_(None),
            social_channels_table.c.enabled.is_(True),
        )
    )
    if channel_ids:
        q = q.where(social_channels_table.c.id.in_(channel_ids))
    rows = await database.fetch_all(q)
    if not rows:
        return []

    results: list[PublishResultItem] = []
    for row in rows:
        d = dict(row)
        cid = str(d["id"])
        creds = _parse_json_field(d.get("credentials_json"), {})
        if not isinstance(creds, dict):
            creds = {}
        item = await publish_article_payload(
            channel_id=cid,
            channel_name=str(d.get("name") or cid),
            provider=str(d.get("provider") or ""),
            credentials=creds,
            article=article,
        )
        results.append(item)
    return results


async def publish_article_to_auto_channels(article_id: str) -> None:
    """If settings allow, push article to channels flagged auto_publish_on_news."""
    settings = get_settings()
    if not settings.SOCIALS_AUTO_PUBLISH_ON_NEWS:
        return
    q = social_channels_table.select().where(
        sa.and_(
            social_channels_table.c.datedeleted.is_(None),
            social_channels_table.c.enabled.is_(True),
            social_channels_table.c.auto_publish_on_news.is_(True),
        )
    )
    rows = await database.fetch_all(q)
    if not rows:
        return
    article = await fetch_article(article_id)
    if not article:
        return
    for row in rows:
        d = dict(row)
        creds = _parse_json_field(d.get("credentials_json"), {})
        if not isinstance(creds, dict):
            creds = {}
        await publish_article_payload(
            channel_id=str(d["id"]),
            channel_name=str(d.get("name") or ""),
            provider=str(d.get("provider") or ""),
            credentials=creds,
            article=article,
        )
