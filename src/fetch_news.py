"""Financial news fetching from Google News RSS and CLS telegraph."""

from __future__ import annotations

import logging
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
import requests

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


@dataclass
class NewsItem:
    title: str
    source: str
    url: str
    published: str
    topic: str


def _parse_pub_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def fetch_google_news_rss(
    query: str,
    topic_name: str,
    lang: str = "zh-CN",
    region: str = "CN",
    max_hours: int = 30,
    max_items: int = 5,
) -> list[NewsItem]:
    encoded_q = urllib.parse.quote(query)
    ceid_lang = "zh-Hans" if lang.lower().startswith("zh") else "en"
    url = (
        f"https://news.google.com/rss/search?q={encoded_q}"
        f"&hl={lang}&gl={region}&ceid={region}:{ceid_lang}"
    )

    items: list[NewsItem] = []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_hours)

    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
    except Exception as exc:
        logger.warning("Google News RSS fetch failed for '%s': %s", topic_name, exc)
        return items

    seen_titles: set[str] = set()
    for entry in feed.entries:
        pub_dt = _parse_pub_date(entry.get("published"))
        if pub_dt and pub_dt < cutoff:
            continue

        raw_title = (entry.get("title") or "").strip()
        if not raw_title:
            continue

        # Google News titles often end with " - Source Name"
        source = ""
        title = raw_title
        if " - " in raw_title:
            parts = raw_title.rsplit(" - ", 1)
            title, source = parts[0].strip(), parts[1].strip()
        if not source and hasattr(entry, "source") and isinstance(entry.source, dict):
            source = entry.source.get("title", "")

        norm = title.lower()[:32]
        if norm in seen_titles:
            continue
        seen_titles.add(norm)

        pub_str = ""
        if pub_dt:
            bj_dt = pub_dt.astimezone(timezone(timedelta(hours=8)))
            pub_str = bj_dt.strftime("%m-%d %H:%M")

        items.append(
            NewsItem(
                title=title,
                source=source or "Google News",
                url=entry.get("link", ""),
                published=pub_str,
                topic=topic_name,
            )
        )
        if len(items) >= max_items:
            break

    return items


def fetch_cls_telegraph(keywords: list[str], max_items: int = 8) -> list[NewsItem]:
    """Fetch CLS (财联社) global telegraph via akshare and filter by keywords."""
    items: list[NewsItem] = []
    if not keywords:
        return items

    try:
        import threading
        import akshare as ak  # type: ignore

        res_box: dict[str, Any] = {}
        err_box: dict[str, BaseException] = {}

        def _fetch_cls():
            try:
                res_box["df"] = ak.stock_info_global_cls(symbol="全部")
            except BaseException as e:
                err_box["err"] = e

        t = threading.Thread(target=_fetch_cls, daemon=True)
        t.start()
        t.join(10.0)
        if t.is_alive():
            raise TimeoutError("CLS telegraph timed out after 10s")
        if "err" in err_box:
            raise err_box["err"]
        df = res_box.get("df")
        if df is None or df.empty:
            return items

        seen: set[str] = set()
        kw_lower = [k.lower() for k in keywords]
        for _, row in df.iterrows():
            title = str(row.get("标题", "") or "").strip()
            content = str(row.get("内容", "") or "").strip()
            text = f"{title} {content}".strip()
            if not text:
                continue

            text_l = text.lower()
            if not any(k in text_l for k in kw_lower):
                continue

            display = title if title else (content[:60] + ("..." if len(content) > 60 else ""))
            norm = display[:28]
            if norm in seen:
                continue
            seen.add(norm)

            pub_date = str(row.get("发布日期", "") or "")
            pub_time = str(row.get("发布时间", "") or "")
            pub_str = f"{pub_date[-5:]} {pub_time[:5]}".strip()

            items.append(
                NewsItem(
                    title=display,
                    source="财联社",
                    url="",
                    published=pub_str,
                    topic="财联社重点快讯",
                )
            )
            if len(items) >= max_items:
                break
    except Exception as exc:
        logger.info("CLS telegraph fetch skipped (non-fatal): %s", exc)

    return items


def fetch_all_news(config: dict[str, Any]) -> dict[str, list[NewsItem]]:
    news_cfg = config.get("news", {})
    max_hours = int(news_cfg.get("max_hours", 30))
    max_per_topic = int(news_cfg.get("max_items_per_topic", 5))

    grouped: dict[str, list[NewsItem]] = {}

    # 1. CLS telegraph first (fast, concise CN market alerts)
    cls_items = fetch_cls_telegraph(news_cfg.get("cls_keywords", []), max_items=6)
    if cls_items:
        grouped["财联社重点快讯"] = cls_items

    # 2. Google News RSS topics
    for topic in news_cfg.get("google_rss_topics", []):
        name = topic["name"]
        items = fetch_google_news_rss(
            query=topic["query"],
            topic_name=name,
            lang=topic.get("lang", "zh-CN"),
            region=topic.get("region", "CN"),
            max_hours=max_hours,
            max_items=max_per_topic,
        )
        if items:
            grouped[name] = items

    return grouped
