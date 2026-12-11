"""Settings → Topics: the subjects you want Home to branch out into. Local only; saving makes no request."""

from __future__ import annotations

import re
import time
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from ..app import Context
from ..recommend.topics import TOPICS
from ..services.discovery import blocked_topics, chosen_topics, clean_topic
from .deps import get_ctx

router = APIRouter(prefix="/api/topics")
MAX_CHOSEN = 40
OK = re.compile(r"^[\w][\w &'+\-./]{1,39}$", re.UNICODE)


def _payload(ctx: Context) -> dict[str, Any]:
    return {"chosen": chosen_topics(ctx.conn), "suggested": TOPICS, "blocked": sorted(blocked_topics(ctx.conn)),
            "max": MAX_CHOSEN}


@router.get("")
async def get_topics(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    return _payload(ctx)


@router.put("")
async def put_topics(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    """``{"chosen": ["woodworking", ...]}``: your whole list (at most 40). Everything is checked first."""
    raw = body.get("chosen")
    if not isinstance(raw, list) or not all(isinstance(t, str) for t in raw):
        raise HTTPException(400, "send {\"chosen\": [\"topic\", ...]}")
    topics = list(dict.fromkeys(clean_topic(t) for t in raw if t.strip()))
    if len(topics) > MAX_CHOSEN:
        raise HTTPException(400, f"pick at most {MAX_CHOSEN} topics")
    for t in topics:
        if not OK.match(t):
            raise HTTPException(400, f"“{t}” is not a usable topic (2 to 40 letters, numbers or spaces)")
    now = int(time.time())
    have = dict(ctx.conn.execute("SELECT topic, added_at FROM chosen_topics").fetchall())
    ctx.conn.execute("BEGIN")
    try:
        ctx.conn.execute("DELETE FROM chosen_topics")
        ctx.conn.executemany("INSERT INTO chosen_topics(topic, added_at) VALUES (?,?)",
                             [(t, have.get(t, now + i)) for i, t in enumerate(topics)])
        # picking a topic you had blocked lifts the block
        for t in topics:
            ctx.conn.execute("DELETE FROM events WHERE type = 'dont_recommend_topic' AND json_extract(payload, '$.topic') = ?", (t,))
        ctx.conn.execute("COMMIT")
    except Exception:
        ctx.conn.execute("ROLLBACK")
        raise
    return _payload(ctx)
