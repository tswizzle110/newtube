"""Runtime configuration.

Order of precedence (highest first): environment variables (NEWTUBE_*),
``newtube.toml`` in the working directory (or the path in NEWTUBE_CONFIG),
then the defaults below. Everything the rest of the code needs is on the
single ``Settings`` object so there is one place to look.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any


@dataclass
class Settings:
    # Where the SQLite DB, caches and secrets live.
    data_dir: Path = Path("data")
    host: str = "0.0.0.0"
    port: int = 8787

    # Which internet protocol to use towards YouTube: "auto" (what the system prefers: often IPv6 if you
    # have it), "4" or "6". Matters because YouTube sees the address you connect from, and a stream URL
    # only works from the address that requested it. Ignored when `outbound_proxy` is set (the proxy
    # decides).
    ip_version: str = "auto"

    # Optional outbound proxy (e.g. "socks5://127.0.0.1:1080"). Applied to
    # every outbound request, including yt-dlp. Empty = direct.
    outbound_proxy: str = ""

    # Global rate limit for YouTube/SponsorBlock API-style requests.
    # Interactive requests (you clicked something) bypass the daily cap but
    # still respect the minimum spacing.
    min_request_interval: float = 0.8   # seconds between requests, before jitter
    request_jitter: float = 0.6         # extra random 0..jitter seconds
    background_daily_cap: int = 2000    # background-lane requests per day
    # Takeout backfill: videos whose details are fetched per rolling 24 hours (0 = never). See jobs/backfill.py.
    backfill_daily_cap: int = 30
    # Related-video lists fetched in the background per rolling 24 h, to find videos from channels you do not
    # subscribe to for the recommender (0 = never; opening a video still fetches its own list).
    related_daily_cap: int = 10
    # Topic searches per rolling 24 h that look for videos about things you have not been watching (0 = never). See services/discovery.py.
    discovery_daily_cap: int = 8
    # Channel pictures (the round pictures in the sidebar) looked up per rolling 24 h for subscribed channels that have none
    # (0 = never). One ordinary channel lookup each, spread over the day. See jobs/scheduler.py.
    channel_picture_daily_cap: int = 40
    # How closely a video in Up next must match the one you are watching: "loose", "normal" or "strict".
    related_strictness: str = "normal"

    # Watch every outside connection this server makes (`newtube privacy-check --log` shows them).
    # "record" (default): note everything, block nothing. "enforce": refuse anything off the allowlist,
    # including yt-dlp's own connections. "off". Run privacy-check first, then consider "enforce".
    egress_mode: str = "record"

    # Text embeddings for "similar to what you watch". "" = the built-in word-hashing embedder (no model needed);
    # otherwise the name of a folder under <data_dir>/models/ holding a sentence-transformers model (install
    # the libraries with `uv sync --extra ml`). Never downloaded by the server. "auto" = GPU when there is one.
    embedding_model: str = ""
    embedding_device: str = "auto"

    # Database snapshots (`newtube backup`): where they go ("" = <data_dir>/backups) and how many to keep.
    backup_dir: str = ""
    backup_keep: int = 14

    # Built frontend (`cd frontend && npm run build`). Default: <repo>/frontend/dist
    frontend_dir: Path = Path(__file__).resolve().parent.parent / "frontend" / "dist"

    # JavaScript runtime yt-dlp uses to solve YouTube's challenges.
    # "deno" (default), "node", "bun" or "quickjs". Leave the path empty to find it on PATH.
    js_runtime: str = "deno"
    js_runtime_path: str = ""

    # Size-capped LRU cache for thumbnails/captions (bytes).
    cache_max_bytes: int = 3 * 1024**3

    # RSS poll interval per channel, seconds (jittered in the scheduler).
    rss_poll_interval: int = 3 * 3600

    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "newtube.db"

    @property
    def backups_path(self) -> Path:
        return Path(self.backup_dir).expanduser() if self.backup_dir else self.data_dir / "backups"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


def _coerce(value: str, to: type) -> Any:
    if to is int:
        return int(value)
    if to is float:
        return float(value)
    if to is Path:
        return Path(value)
    return value


def load_settings(env: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ) if env is None else env
    s = Settings()
    cfg_path = Path(env.get("NEWTUBE_CONFIG", "newtube.toml"))
    file_values: dict[str, Any] = {}
    if cfg_path.is_file():
        file_values = tomllib.loads(cfg_path.read_text())
    types = {f.name: f.type for f in fields(Settings)}
    simple = {"int": int, "float": float, "Path": Path, "str": str}
    for name, tname in types.items():
        if name == "extra":
            continue
        typ = simple.get(tname if isinstance(tname, str) else tname.__name__, str)
        if name in file_values:
            setattr(s, name, typ(file_values[name]))
        env_key = f"NEWTUBE_{name.upper()}"
        if env_key in env:
            setattr(s, name, _coerce(env[env_key], typ))
    if s.egress_mode not in ("record", "enforce", "off"):
        raise ValueError(f"egress_mode must be \"record\", \"enforce\" or \"off\", not {s.egress_mode!r}")
    s.related_strictness = str(s.related_strictness)
    if s.related_strictness not in ("loose", "normal", "strict"):
        raise ValueError(f"related_strictness must be \"loose\", \"normal\" or \"strict\", not {s.related_strictness!r}")
    s.ip_version = str(s.ip_version)
    if s.ip_version not in ("auto", "4", "6"):
        raise ValueError(f"ip_version must be \"auto\", \"4\" or \"6\", not {s.ip_version!r}")
    return s
