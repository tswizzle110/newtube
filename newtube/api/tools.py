"""Settings → Status and tools: what you would otherwise check or run in a terminal, as one status page and a few buttons.

Everything here is local, except "Search a topic now" which makes one ordinary discovery search (counted against its daily
cap, like the background ones)."""

from __future__ import annotations

import asyncio
import importlib.metadata as md
import json
import sys
import time
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from ..app import Context
from ..backup import BackupError, list_backups, make_backup
from ..jobs.backfill import progress as backfill_progress
from ..ml import ranker
from ..ml.store import count_pending, embed_pending
from ..net import audit
from ..services import discovery as dz
from .deps import get_ctx

router = APIRouter(prefix="/api/tools")

# Everything newtube can do from a terminal, for the page's "Terminal commands" list: (what it does, the command).
COMMANDS = [
    ("Start newtube", "uv run newtube serve"),
    ("Set or change the login password", "uv run newtube passwd"),
    ("Check that YouTube extraction works from this computer (a few real requests)", "uv run newtube selftest"),
    ("Prove which outside hosts newtube contacts (runs the self-test while watching every connection)", "uv run newtube privacy-check"),
    ("Same, but show what the running server has contacted so far", "uv run newtube privacy-check --log"),
    ("Look inside a Google Takeout before importing it (reads only)", "uv run newtube takeout inspect ~/takeout-*.zip"),
    ("Import a Google Takeout (try --dry-run first)", "uv run newtube takeout import ~/takeout-*.zip"),
    ("Update yt-dlp (do this when videos stop loading), then restart newtube", "uv lock --upgrade-package yt-dlp && uv sync"),
    ("Update newtube and restart it (pull, install, rebuild the page, restart): run this after every change", "bash deploy/update.sh"),
    ("Restart newtube when it runs as a service", "systemctl --user restart newtube"),
    ("See newtube's recent log when it runs as a service", "journalctl --user -u newtube -n 80"),
    ("Progress of filling in imported videos' details", "uv run newtube backfill status"),
    ("How much the learned ranker has to learn from, and how good it is", "uv run newtube ranker"),
    ("Retrain the learned ranker now", "uv run newtube ranker train"),
    ("Embedding status / speed test / embed everything now", "uv run newtube ml status   (or: check, embed)"),
    ("Save a copy of the database now", "uv run newtube backup"),
    ("List saved copies of the database", "uv run newtube backup --list"),
    ("Apply database changes (newtube does this itself on start)", "uv run newtube migrate"),
]


def _version(name: str) -> str:
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return "not installed"


def _embedder(ctx: Context):
    from .recommendations import _embedder as get
    return get(ctx.settings)


def _discovery(ctx: Context, now: int) -> dict[str, Any]:
    conn = ctx.conn
    stats = dz.topic_stats(conn, now)
    topics = [{"topic": r["topic"], "kind": r["kind"], "found": r["found"], "searched": r["last_search_at"],
               "shown": stats.get(r["topic"], (0, 0))[0], "opened": stats.get(r["topic"], (0, 0))[1]}
              for r in conn.execute("SELECT topic, kind, found, last_search_at FROM discovery_topics WHERE last_search_at IS NOT NULL"
                                    " ORDER BY last_search_at DESC LIMIT 40")]
    return {"used_24h": conn.execute("SELECT count(*) FROM events WHERE type='discovery_search' AND ts > ?", (now - 86400,)).fetchone()[0],
            "cap": ctx.settings.discovery_daily_cap, "videos": conn.execute("SELECT count(*) FROM discovered").fetchone()[0],
            "blocked": sorted(dz.blocked_topics(conn)), "topics": topics}


def _status(ctx: Context) -> dict[str, Any]:
    now = int(time.time())
    conn, s = ctx.conn, ctx.settings
    out: dict[str, Any] = {
        "versions": {"python": sys.version.split()[0], "yt_dlp": _version("yt-dlp"), "scikit_learn": _version("scikit-learn"),
                     "newtube": _version("newtube")},
        "ranker": ranker.status(conn),
        "discovery": _discovery(ctx, now),
        "backfill": backfill_progress(conn, s.backfill_daily_cap, now),
        "backups": {"dir": str(s.backups_path), "keep": s.backup_keep,
                    "items": [{"name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "at": int(p.stat().st_mtime)}
                              for p in list_backups(s.backups_path)[-8:][::-1]]},
        "commands": COMMANDS,
    }
    try:
        e = _embedder(ctx)
        out["embeddings"] = {"model": e.name, "device": getattr(e, "device", "built-in word-hashing embedder (no model needed)"),
                             "pending": count_pending(conn, e.name),
                             "done": conn.execute("SELECT count(*) FROM video_embeddings WHERE model=?", (e.name,)).fetchone()[0]}
    except Exception as exc:  # noqa: BLE001
        out["embeddings"] = {"error": str(exc)}
    entries = audit.load_entries(conn)
    out["privacy"] = {"report": audit.format_report(entries, with_dates=True), "violations": len(audit.violations(entries)),
                      "mode": s.egress_mode}
    return out


@router.get("")
async def status(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    return await asyncio.to_thread(_status, ctx)


@router.post("/ranker/train")
async def train_ranker(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    """Retrain the learned ranker now (a few seconds to a minute on a big log)."""
    name = None
    try:
        name = _embedder(ctx).name
    except Exception:  # noqa: BLE001
        pass
    out = await asyncio.to_thread(ranker.train, ctx.conn, name)
    return {**out, "status": ranker.status(ctx.conn)}


@router.post("/backup")
async def backup(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    try:
        b = await asyncio.to_thread(make_backup, ctx.conn, ctx.settings.backups_path, ctx.settings.backup_keep)
    except BackupError as e:
        raise HTTPException(500, str(e)) from None
    return {"path": str(b.path), "mb": round(b.size / 1e6, 1), "events": b.events, "videos": b.videos}


@router.post("/embed")
async def embed(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    """Embed up to 256 videos that are waiting (the background job does the same, a few at a time)."""
    try:
        e = _embedder(ctx)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from None
    n = await asyncio.to_thread(embed_pending, ctx.conn, e, 256)
    return {"embedded": n, "pending": count_pending(ctx.conn, e.name)}


@router.post("/topic/unblock")
async def unblock_topic(body: dict[str, Any] = Body(...), ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    """Undo "Not interested in this topic"."""
    topic = body.get("topic")
    if not isinstance(topic, str) or not topic:
        raise HTTPException(400, "send {\"topic\": \"...\"}")
    ctx.conn.execute("DELETE FROM events WHERE type = 'dont_recommend_topic' AND json_extract(payload, '$.topic') = ?", (topic,))
    return {"blocked": sorted(dz.blocked_topics(ctx.conn))}


@router.post("/discovery/search")
async def discovery_search(ctx: Context = Depends(get_ctx)) -> dict[str, Any]:
    """One topic search now (the same thing the background job does a few times a day, and counted the same way)."""
    if ctx.extractor is None:
        raise HTTPException(400, "no YouTube extractor is running")
    d = dz.Discovery(ctx.conn, ctx.extractor)
    result = await d.step(max(ctx.settings.discovery_daily_cap, 0))
    row = ctx.conn.execute("SELECT topic, found FROM discovery_topics ORDER BY last_search_at DESC LIMIT 1").fetchone()
    return {"result": result, "topic": row["topic"] if row else None, "found": row["found"] if row else 0}
