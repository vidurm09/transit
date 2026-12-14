"""RSS feed aggregator for vidur.us Morning Wire (F1, NFL, EDM/Rap/Psych Rock)."""

from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

logger = logging.getLogger(__name__)

FEEDS = [
    {
        "url": "https://www.autosport.com/rss/f1/news/",
        "cat": "F1",
        "tag": "FORMULA 1",
        "source": "Autosport",
        "limit": 3,
    },
    {
        "url": "https://www.nbcsports.com/nfl/profootballtalk.rss",
        "cat": "NFL",
        "tag": "NFL",
        "source": "ProFootballTalk",
        "limit": 3,
    },
    {
        "url": "https://dancingastronaut.com/feed/",
        "cat": "MUSIC",
        "tag": "NEW MUSIC · EDM",
        "source": "Dancing Astronaut",
        "limit": 2,
    },
    {
        "url": "https://pitchfork.com/feed/feed-album-reviews/rss",
        "cat": "MUSIC",
        "tag": "ALBUM REVIEW",
        "source": "Pitchfork",
        "limit": 3,
    },
    {
        "url": "https://daily.bandcamp.com/feed",
        "cat": "MUSIC",
        "tag": "NEW RELEASE",
        "source": "Bandcamp Daily",
        "limit": 2,
    },
]

ATOM_NS = "{http://www.w3.org/2005/Atom}"
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
REQUEST_TIMEOUT = 10
USER_AGENT = "vidur.us-feed-bot/1.0"


def clean_text(raw: str | None, max_len: int = 165) -> str:
    if not raw:
        return ""
    text = WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", raw))).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rsplit(" ", 1)[0] + "…"
    return text


def infer_music_tag(default_tag: str, title: str, deck: str) -> str:
    blob = f"{title} {deck}".lower()
    if any(k in blob for k in ("psych", "krautrock", "shoegaze", "fuzz", "stoner", "neo-psych")):
        return "NEW MUSIC · PSYCH ROCK"
    if any(k in blob for k in ("rap", "hip-hop", "hip hop", "mc ", "mixtape", "trap")):
        return "NEW MUSIC · RAP"
    if any(
        k in blob
        for k in ("edm", "house", "techno", "drum & bass", "dnb", "electronic", "dubstep", "synth")
    ):
        return "NEW MUSIC · EDM"
    return default_tag


def parse_pubdate(raw: str | None) -> str:
    if not raw:
        return datetime.now(timezone.utc).isoformat()
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


def fetch_feed(cfg: dict) -> list[dict]:
    resp = requests.get(
        cfg["url"],
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.content)

    items: list[dict] = []
    entries = root.findall(".//item") or root.findall(f".//{ATOM_NS}entry")
    for entry in entries[: cfg["limit"]]:
        title = clean_text(
            entry.findtext("title") or entry.findtext(f"{ATOM_NS}title"),
            max_len=120,
        )
        link = entry.findtext("link")
        if not link:
            link_el = entry.find(f"{ATOM_NS}link")
            link = link_el.attrib.get("href", "") if link_el is not None else ""
        desc = clean_text(
            entry.findtext("description")
            or entry.findtext(f"{ATOM_NS}summary")
            or entry.findtext(f"{ATOM_NS}content"),
            max_len=165,
        )
        pub = parse_pubdate(
            entry.findtext("pubDate")
            or entry.findtext(f"{ATOM_NS}updated")
            or entry.findtext(f"{ATOM_NS}published")
        )
        if not title or not link:
            continue
        tag = infer_music_tag(cfg["tag"], title, desc) if cfg["cat"] == "MUSIC" else cfg["tag"]
        items.append(
            {
                "cat": cfg["cat"],
                "tag": tag,
                "source": cfg["source"],
                "title": title,
                "deck": desc,
                "url": link.strip(),
                "publishedAt": pub,
            }
        )
    return items


def fetch_all_feeds(max_items: int = 12) -> dict:
    collected: list[dict] = []
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as executor:
        futures = {executor.submit(fetch_feed, cfg): cfg for cfg in FEEDS}
        for future in as_completed(futures):
            cfg = futures[future]
            try:
                collected.extend(future.result())
            except Exception as exc:
                logger.warning("Skipping feed %s: %s", cfg["source"], exc)

    collected.sort(key=lambda x: x["publishedAt"], reverse=True)
    return {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "items": collected[:max_items],
    }
