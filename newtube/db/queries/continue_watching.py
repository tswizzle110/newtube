"""Mark as watched: finish a half-watched video without watching the rest."""

from __future__ import annotations

import sqlite3
import time


def mark_watched(conn: sqlite3.Connection, video_id: str, now: int | None = None) -> bool:
    cur = conn.execute("UPDATE video_progress SET completed=1, updated_at=? WHERE video_id=?",
                       (now if now is not None else int(time.time()), video_id))
    return bool(cur.rowcount)
