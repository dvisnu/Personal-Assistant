"""Headlines from Google News's RSS feed (free, no key; for personal, non-commercial use).

Pure logic, no Hermes imports: testable on its own. The feed gives title, publisher and time,
NOT the article text, and its links are Google redirects.
"""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Optional

FEED = "https://news.google.com/rss"
MAX_HOURS = 24 * 7
MAX_ITEMS = 25
MAX_BYTES = 3_000_000


def fetch_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "personal-assistant"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read(MAX_BYTES)


def feed_url(topic: str, hours: int, country: str) -> str:
    where = {"hl": "en", "gl": country, "ceid": f"{country}:en"}
    if not topic:
        return f"{FEED}?{urllib.parse.urlencode(where)}"
    window = f"{hours}h" if hours <= 24 else f"{-(-hours // 24)}d"
    return f"{FEED}/search?{urllib.parse.urlencode({'q': f'{topic} when:{window}', **where})}"


def headlines(topic: str = "", hours: int = 24, limit: int = 12, country: str = "US",
              fetch: Callable[[str], bytes] = fetch_bytes, now: Optional[datetime] = None) -> dict:
    """Newest first, deduplicated, and really inside the time window (we check the dates
    ourselves: the feed's own filter is approximate)."""
    topic = " ".join(topic.split())[:200]
    hours = max(1, min(int(hours), MAX_HOURS))
    limit = max(1, min(int(limit), MAX_ITEMS))
    country = country.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("country must be a two-letter code, e.g. US, GB, IN")
    now = now or datetime.now(timezone.utc)
    raw = fetch(feed_url(topic, hours, country))
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:  # no entity-expansion tricks in a feed
        raise ValueError("the news feed returned something unexpected")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"the news feed could not be read: {exc}") from exc

    found, seen = [], set()
    for item in root.iter("item"):
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue  # undated: we can't call it recent
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if not now - timedelta(hours=hours) <= published <= now + timedelta(hours=1):
            continue
        source = (item.findtext("source") or "").strip()
        title = (item.findtext("title") or "").strip()
        if source:
            title = title.removesuffix(f" - {source}")
        key = re.sub(r"\W+", " ", title.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        found.append((published, {"title": title, "source": source or "unknown",
                                  "published": published.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                                  "link": (item.findtext("link") or "").strip()}))
    # The feed ranks by relevance: keep its best `limit`, then show those newest first.
    best = sorted(found[:limit], key=lambda pair: pair[0], reverse=True)
    return {"topic": topic or "top stories", "window_hours": hours, "found": len(found),
            "headlines": [item for _, item in best]}
