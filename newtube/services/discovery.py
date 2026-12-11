"""Discovery: look for videos on subjects you have not been watching, so Home is not stuck in one cycle.

Once in a while (a few times a day, within its own cap) one YouTube search is made for a TOPIC. Two kinds of topic:

* **near**: a tag that videos you watched carry (the next ring out from what you already like);
* **far**: a broad subject from ``recommend/topics.py`` (the way to meet things you have never heard of).

Which topic gets searched is a bandit: each topic has a record from Home (shown / clicked / watched, read from the
impressions and watch sessions), and Thompson sampling picks one, so topics you respond to come back and ones you ignore
fade, while untried ones still get their chance. "Not interested in this topic" blocks it for good.
The videos found are stored like any other video and tagged with their topic (``discovered``); the recommender decides
whether and where they appear. Nothing here is shared: the search text is a topic word, never anything about you."""

from __future__ import annotations

import json
import logging
import random
import sqlite3
import time
from collections import Counter

from ..db.queries.events import log_event
from ..extract.base import BotCheck, ExtractionError, Extractor, VideoSummary
from ..net.ratelimit import DailyCapReached
from ..recommend.topics import TOPICS

log = logging.getLogger("newtube.discovery")
DAY = 86400
RESEARCH_AFTER_DAYS = 14          # a topic is searched again no sooner than this
CHOSEN_RESEARCH_AFTER_DAYS = 3    # ...a topic you picked, sooner (with a different angle each time: see ANGLES)
CHOSEN_SHARE = 0.5                # about this share of the searches go to topics you picked (when you picked any)
# What gets added to the topic of a repeat search so it brings up different videos than the last time.
ANGLES = ("", "explained", "documentary", "for beginners", "history", "new", "tutorial", "deep dive", "review", "amazing", "how it works", "story")
KEEP_PER_SEARCH = 12
MIN_SECONDS = 240                 # no clips
MIN_VIEWS = 2000


def topic_stats(conn: sqlite3.Connection, now: int, days: int = 90) -> dict[str, tuple[int, int]]:
    """topic -> (cards shown on Home, how many of them you opened), over the last ``days``."""
    out: dict[str, tuple[int, int]] = {}
    for r in conn.execute(
            "SELECT d.topic, count(*), COALESCE(sum(i.clicked), 0) FROM impressions i JOIN discovered d ON d.video_id = i.video_id"
            " WHERE i.surface = 'for_you' AND i.ts > ? GROUP BY d.topic", (now - days * DAY,)):
        out[r[0]] = (r[1], r[2])
    return out


def liked_topics(conn: sqlite3.Connection) -> Counter:
    """Topics of discovered videos you actually watched (a quarter of it or more) - they are worth more than a click."""
    c: Counter = Counter()
    for r in conn.execute(
            "SELECT d.topic FROM discovered d JOIN watch_sessions w ON w.video_id = d.video_id"
            " WHERE w.duration > 0 AND w.max_position >= 0.25 * w.duration"):
        c[r[0]] += 1
    return c


def chosen_topics(conn: sqlite3.Connection) -> list[str]:
    """The topics you picked in Settings, oldest pick first."""
    return [r[0] for r in conn.execute("SELECT topic FROM chosen_topics ORDER BY added_at, topic")]


def clean_topic(raw: str) -> str:
    return " ".join(str(raw).lower().split())[:40]


def blocked_topics(conn: sqlite3.Connection) -> set[str]:
    """Topics you said you are not interested in (from a card's menu)."""
    out = set()
    for r in conn.execute("SELECT payload FROM events WHERE type = 'dont_recommend_topic'"):
        try:
            topic = (json.loads(r[0]) or {}).get("topic")
        except (ValueError, TypeError):
            continue
        if isinstance(topic, str):
            out.add(topic)
    return out


def candidate_topics(conn: sqlite3.Connection, now: int) -> list[tuple[str, str]]:
    """(topic, kind) not blocked and not searched recently."""
    blocked = blocked_topics(conn)
    known = {r["topic"]: r for r in conn.execute("SELECT topic, last_search_at, blocked FROM discovery_topics")}
    tags: Counter = Counter()
    for r in conn.execute("SELECT v.tags FROM videos v WHERE v.tags IS NOT NULL AND v.tags <> '[]' AND EXISTS"
                          " (SELECT 1 FROM watch_sessions w WHERE w.video_id = v.id)"):
        try:
            for t in json.loads(r[0]):
                t = str(t).strip().lower()
                if 4 <= len(t) <= 30:
                    tags[t] += 1
        except (ValueError, TypeError):
            continue
    near = [t for t, n in tags.most_common(60) if n >= 2]
    chosen = chosen_topics(conn)
    out: list[tuple[str, str]] = []
    for topic, kind in [(t, "chosen") for t in chosen] + [(t, "near") for t in near] + [(t, "far") for t in TOPICS]:
        if topic in blocked and kind != "chosen":
            continue
        if kind != "chosen" and topic in chosen:
            continue
        k = known.get(topic)
        wait = CHOSEN_RESEARCH_AFTER_DAYS if kind == "chosen" else RESEARCH_AFTER_DAYS
        if k and ((k["blocked"] and kind != "chosen") or (k["last_search_at"] and now - k["last_search_at"] < wait * DAY)):
            continue
        out.append((topic, kind))
    return out


def pick_topic(conn: sqlite3.Connection, now: int, rng: random.Random | None = None) -> tuple[str, str] | None:
    rng = rng or random
    cands = candidate_topics(conn, now)
    if not cands:
        return None
    stats, liked = topic_stats(conn, now), liked_topics(conn)
    chosen = [c for c in cands if c[1] == "chosen"]
    if chosen and rng.random() < CHOSEN_SHARE:             # a share of the searches always goes to what you picked
        cands = chosen
    best, best_draw = None, -1.0
    for topic, kind in cands:
        shown, clicked = stats.get(topic, (0, 0))
        a = {"chosen": 4.0, "near": 2.0}.get(kind, 1.0) + clicked + 2 * liked[topic]
        b = 2.0 + max(0, shown - clicked) * 0.5
        draw = rng.betavariate(a, b)
        if draw > best_draw:
            best, best_draw = (topic, kind), draw
    return best


class Discovery:
    def __init__(self, conn: sqlite3.Connection, extractor: Extractor, *, rng: random.Random | None = None) -> None:
        self.conn, self.extractor, self.rng = conn, extractor, rng or random.Random()

    def used_last_day(self, now: int) -> int:
        return self.conn.execute("SELECT count(*) FROM events WHERE type='discovery_search' AND ts > ?", (now - DAY,)).fetchone()[0]

    async def step(self, daily_cap: int, now: int | None = None) -> str:
        """One search. 'fetched', 'idle', 'capped' or 'failed'."""
        now = now if now is not None else int(time.time())
        if daily_cap <= 0:
            return "idle"
        if self.used_last_day(now) >= daily_cap:
            return "capped"
        picked = pick_topic(self.conn, now, self.rng)
        if picked is None:
            return "idle"
        topic, kind = picked
        row = self.conn.execute("SELECT searches FROM discovery_topics WHERE topic=?", (topic,)).fetchone()
        angle = ANGLES[(row["searches"] if row else 0) % len(ANGLES)] if kind == "chosen" else ""
        query = f"{topic} {angle}".strip()
        log_event(self.conn, "discovery_search", ts=now, payload={"topic": topic, "query": query})      # counted BEFORE asking
        try:
            found = [i for i in await self.extractor.search(query, "video", 25, background=True) if isinstance(i, VideoSummary)]
        except DailyCapReached:
            return "capped"
        except BotCheck:
            log.warning("YouTube asked for a bot check; discovery paused for this cycle")
            return "capped"
        except (ExtractionError, Exception) as e:  # noqa: BLE001
            log.info("discovery search %r failed: %s", topic, e)
            self._mark(topic, kind, now, 0)
            return "failed"
        return "fetched" if self.store(topic, kind, found, now) else "failed"

    def _mark(self, topic: str, kind: str, now: int, found: int) -> None:
        self.conn.execute("INSERT INTO discovery_topics(topic, kind, last_search_at, found, searches) VALUES (?,?,?,?,1)"
                          " ON CONFLICT(topic) DO UPDATE SET last_search_at=excluded.last_search_at, found=excluded.found,"
                          " kind=excluded.kind, searches=searches+1",
                          (topic, kind, now, found))

    def store(self, topic: str, kind: str, found: list[VideoSummary], now: int) -> int:
        good = [v for v in found if not v.is_live and v.channel_id and v.channel_id.startswith("UC")
                and (v.duration or 0) >= MIN_SECONDS and (v.view_count or 0) >= MIN_VIEWS][:KEEP_PER_SEARCH]
        c = self.conn
        c.execute("BEGIN")
        try:
            for v in good:
                c.execute("INSERT OR IGNORE INTO channels(id, title, created_at) VALUES (?,?,?)",
                          (v.channel_id, v.channel_title or v.channel_id, now))
                c.execute("INSERT OR IGNORE INTO videos(id, channel_id, title, duration, view_count, published_at, first_seen_at)"
                          " VALUES (?,?,?,?,?,?,?)", (v.id, v.channel_id, v.title, v.duration, v.view_count, v.published_at, now))
                c.execute("INSERT OR IGNORE INTO discovered(video_id, topic, found_at) VALUES (?,?,?)", (v.id, topic, now))
            self._mark(topic, kind, now, len(good))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        return len(good)
