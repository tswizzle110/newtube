"""Mark a half-watched video as watched (from its card's menu on Home). Local only."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..app import Context
from ..db.queries import continue_watching as cw
from ..db.queries.events import log_event
from .deps import get_ctx, valid_video_id

router = APIRouter(prefix="/api/continue")


@router.post("/{video_id}/done")
async def mark_watched(video_id: str, ctx: Context = Depends(get_ctx)) -> dict[str, bool]:
    """"Mark as watched": it counts as finished, so it stops coming back on Home (it stays in History)."""
    done = cw.mark_watched(ctx.conn, valid_video_id(video_id))
    if done:
        log_event(ctx.conn, "mark_watched", video_id=video_id)
    return {"done": done}
