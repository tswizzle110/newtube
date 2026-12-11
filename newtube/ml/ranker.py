"""The learned ranker for Home: what YouTube's ranking stage does, at the size of one person.

YouTube ranks candidates with a model trained on its own log of what it showed people: it predicts the chance you open a
video and how much of it you would watch, and ranks by the product (expected watch time, not clicks alone). This does the
same with two scikit-learn models trained on THIS server's log (``impressions``: every card Home showed, whether it was
opened; ``watch_sessions``: how much you then watched):

    click model    P(you open it)            gradient-boosted trees, label = the impression was clicked
    watch model    fraction you would watch  gradient-boosted trees, label = how far you got, among the clicked

    score = P(open) * fraction watched

Features describe you (how much you watch the channel, how close the video is to your taste), the video (age, length,
popularity, whether you subscribe), and the history of showing it (a video or channel shown many times and never
opened). Every feature is worked out AS OF the moment of each logged impression (what the channel's interest was then, how
often it had been shown by then), so the model learns from what was knowable at the time, not from what you did later.
The card's position is a feature while training (top cards get opened more) and is set to 0 when ranking, which is the
standard way to keep the model from learning "the first card is good".

A newly trained model is checked on the most recent fifth of the log it did not train on (AUC); if it is no better than
a little above chance it is stored but NOT used, and Home keeps the hand-weighted formula (recommend/baseline.py).
Until there is enough log (a few hundred impressions and a few dozen opens) it simply does not exist. All local."""

from __future__ import annotations

import json
import logging
import math
import pickle
import sqlite3
import time
from collections import defaultdict

log = logging.getLogger("newtube.ranker")

DAY = 86400
MIN_IMPRESSIONS = 300
MIN_CLICKS = 30
MIN_WATCH_SAMPLES = 25
MIN_AUC = 0.56
MAX_ROWS = 40_000
RETRAIN_AFTER = 20 * 3600
RETRAIN_NEW_IMPRESSIONS = 150

FEATURES = (
    "affinity", "subscribed", "saved", "related", "taste", "has_taste", "age_log", "age_known", "duration_log", "views_log",
    "prior_unclicked", "channel_shown_log", "channel_ctr", "in_progress", "discovered", "chosen", "hour", "position_log",
)


def vector(f: dict[str, float]) -> list[float]:
    return [float(f.get(name, 0.0)) for name in FEATURES]


def features(row, *, ts: int, affinity: float, related: float, taste: float | None, prior_unclicked: int,
             channel_shown: int, channel_clicked: int, in_progress: float, discovered: bool, position: int = 0,
             chosen: bool = False) -> dict[str, float]:
    """One candidate's features. ``row``: id/channel_id/published_at/duration/view_count/subscribed/saved."""
    age_known = 1.0 if row["published_at"] else 0.0
    age_days = max(0.0, (ts - row["published_at"]) / DAY) if row["published_at"] else 0.0
    return {
        "affinity": affinity, "subscribed": 1.0 if row["subscribed"] else 0.0, "saved": 1.0 if row["saved"] else 0.0,
        "related": related, "taste": taste if taste is not None else 0.0, "has_taste": 0.0 if taste is None else 1.0,
        "age_log": math.log1p(age_days), "age_known": age_known,
        "duration_log": math.log1p((row["duration"] or 0) / 60), "views_log": math.log10(max(row["view_count"] or 0, 1)),
        "prior_unclicked": min(prior_unclicked, 20), "channel_shown_log": math.log1p(channel_shown),
        "channel_ctr": (channel_clicked + 0.5) / (channel_shown + 5.0), "in_progress": in_progress,
        "discovered": 1.0 if discovered else 0.0, "chosen": 1.0 if chosen else 0.0, "hour": time.localtime(ts).tm_hour, "position_log": math.log1p(position),
    }


# ---------------------------------------------------------------------------- the live side

class Model:
    def __init__(self, click, watch, trained_at: int, meta: dict) -> None:
        self.click, self.watch, self.trained_at, self.meta = click, watch, trained_at, meta

    def predict(self, rows: list[list[float]]) -> list[tuple[float, float]]:
        """[(P(open), fraction you would watch)] for each feature vector."""
        if not rows:
            return []
        p = self.click.predict_proba(rows)[:, 1]
        frac = self.watch.predict(rows) if self.watch is not None else [self.meta.get("mean_watch", 0.5)] * len(rows)
        return [(float(a), min(1.0, max(0.05, float(b)))) for a, b in zip(p, frac)]


_loaded: dict[int, tuple[int, Model | None]] = {}


def load(conn: sqlite3.Connection) -> Model | None:
    """The stored model if it passed its check, else None. Unpickled once per training."""
    row = conn.execute("SELECT trained_at, active FROM ranker_model WHERE id = 1").fetchone()
    if row is None or not row["active"]:
        return None
    cached = _loaded.get(id(conn))
    if cached and cached[0] == row["trained_at"]:
        return cached[1]
    blob = conn.execute("SELECT blob, meta FROM ranker_model WHERE id = 1").fetchone()
    try:
        click, watch = pickle.loads(blob["blob"])        # noqa: S301 - written by this program, into this database
        meta = json.loads(blob["meta"])
        # (a model trained when the features were different cannot be used: it is retrained, see ``due``)
        model = Model(click, watch, row["trained_at"], meta) if meta.get("features") == list(FEATURES) else None
    except Exception:  # noqa: BLE001 - an unreadable model (another scikit-learn version) means "no model"
        log.warning("the stored ranker could not be read; using the hand-weighted formula until it is retrained")
        model = None
    _loaded[id(conn)] = (row["trained_at"], model)
    return model


def channel_counts(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """channel -> (times Home showed one of its videos, times one was opened), for the live side."""
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT v.channel_id, count(*), COALESCE(sum(i.clicked), 0) FROM impressions i JOIN videos v ON v.id = i.video_id"
        " WHERE i.surface = 'for_you' AND v.channel_id IS NOT NULL GROUP BY v.channel_id")}


def status(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT trained_at, samples, clicks, auc, active, meta FROM ranker_model WHERE id = 1").fetchone()
    n, c = conn.execute("SELECT count(*), COALESCE(sum(clicked), 0) FROM impressions WHERE surface = 'for_you'").fetchone()
    out = {"impressions": n, "clicks": c, "needs_impressions": MIN_IMPRESSIONS, "needs_clicks": MIN_CLICKS, "trained": row is not None}
    if row:
        out.update({"trained_at": row["trained_at"], "samples": row["samples"], "auc": row["auc"], "active": bool(row["active"]),
                    "importance": json.loads(row["meta"]).get("importance", {})})
    return out


def due(conn: sqlite3.Connection, now: int) -> bool:
    n, c = conn.execute("SELECT count(*), COALESCE(sum(clicked), 0) FROM impressions WHERE surface = 'for_you'").fetchone()
    if n < MIN_IMPRESSIONS or c < MIN_CLICKS:
        return False
    row = conn.execute("SELECT trained_at, samples, meta FROM ranker_model WHERE id = 1").fetchone()
    if row is None or json.loads(row["meta"]).get("features") != list(FEATURES):
        return True                                    # none yet, or trained on other features (this version added one)
    return now - row["trained_at"] > RETRAIN_AFTER and n - row["samples"] >= RETRAIN_NEW_IMPRESSIONS


# ---------------------------------------------------------------------------- training

def _interest_by_day(conn: sqlite3.Connection, now: int, days: list[int]) -> dict[int, dict[str, float]]:
    """channel -> interest (top channel = 1) as it stood at the end of each of ``days`` (day numbers)."""
    from ..recommend.baseline import interest_rows       # (local: baseline imports this module)
    rows = sorted((ts, ch, w) for _v, ch, w, ts in interest_rows(conn, now) if ch and w > 0)
    decay = math.log(2) / (180.0 * DAY)
    out: dict[int, dict[str, float]] = {}
    for d in days:
        end = (d + 1) * DAY
        total: dict[str, float] = defaultdict(float)
        for ts, ch, w in rows:
            if ts > end:
                break
            total[ch] += w * math.exp(-decay * (end - ts))
        top = max(total.values(), default=0.0)
        out[d] = {c: v / top for c, v in total.items()} if top else {}
    return out


def build_dataset(conn: sqlite3.Connection, embed_model: str | None, now: int):
    """(feature vectors, clicked labels, watched fractions or None, impression times), oldest first."""
    from ..recommend.baseline import related_support, Weights     # (local: baseline imports this module)
    imps = conn.execute(
        "SELECT i.ts, i.video_id, i.position, i.clicked FROM impressions i WHERE i.surface = 'for_you' AND i.ts > ?"
        " ORDER BY i.ts DESC LIMIT ?", (now - 120 * DAY, MAX_ROWS)).fetchall()[::-1]
    if not imps:
        return [], [], [], []
    ids = list({r["video_id"] for r in imps})
    meta: dict[str, object] = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        for r in conn.execute(
                "SELECT v.id, v.channel_id, v.published_at, v.duration, v.view_count, (s.channel_id IS NOT NULL) AS subscribed,"
                " EXISTS (SELECT 1 FROM playlist_items it JOIN playlists pl ON pl.id = it.playlist_id"
                "         WHERE it.video_id = v.id AND pl.kind = 'watch_later') AS saved,"
                " EXISTS (SELECT 1 FROM discovered d WHERE d.video_id = v.id) AS disc"
                " FROM videos v LEFT JOIN subscriptions s ON s.channel_id = v.channel_id"
                f" WHERE v.id IN ({','.join('?' * len(chunk))})", chunk):
            meta[r["id"]] = r
    topic_of = {r[0]: r[1] for r in conn.execute("SELECT video_id, topic FROM discovered")}
    chosen = {r[0] for r in conn.execute("SELECT topic FROM chosen_topics")}
    support = related_support(conn, now, Weights())
    sims = _taste_sims(conn, embed_model, ids, now)
    by_day = _interest_by_day(conn, now, sorted({r["ts"] // DAY for r in imps}))
    sessions: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for r in conn.execute("SELECT video_id, started_at, max_position, duration FROM watch_sessions WHERE duration > 0"):
        sessions[r["video_id"]].append((r["started_at"], min(1.0, r["max_position"] / r["duration"])))
    unclicked: dict[str, int] = defaultdict(int)
    ch_shown: dict[str, int] = defaultdict(int)
    ch_clicked: dict[str, int] = defaultdict(int)
    X, y, frac, times = [], [], [], []
    for r in imps:
        m = meta.get(r["video_id"])
        if m is not None:
            ch = m["channel_id"]
            f = features(m, ts=r["ts"], affinity=by_day[r["ts"] // DAY].get(ch, 0.0), related=support.get(r["video_id"], 0.0),
                         taste=sims.get(r["video_id"]), prior_unclicked=unclicked[r["video_id"]],
                         channel_shown=ch_shown[ch] if ch else 0, channel_clicked=ch_clicked[ch] if ch else 0,
                         in_progress=0.0, discovered=bool(m["disc"]), position=r["position"] or 0,
                         chosen=topic_of.get(r["video_id"]) in chosen)
            X.append(vector(f)); y.append(1 if r["clicked"] else 0); times.append(r["ts"])
            watched = None
            if r["clicked"]:
                near = [fr for st, fr in sessions.get(r["video_id"], ()) if r["ts"] - 60 <= st <= r["ts"] + DAY]
                watched = max(near) if near else None
            frac.append(watched)
            if ch:
                ch_shown[ch] += 1
                ch_clicked[ch] += 1 if r["clicked"] else 0
        if r["clicked"]:
            unclicked[r["video_id"]] = 0
        else:
            unclicked[r["video_id"]] += 1
    return X, y, frac, times


def _taste_sims(conn, embed_model, ids, now) -> dict[str, float]:
    """Cosine to your taste for each video, leaving the video itself out of the taste (it would flatter what you opened)."""
    if not embed_model:
        return {}
    from .embedder import normalize
    from .store import dot, load_vectors
    from .taste import taste_parts
    parts = taste_parts(conn, embed_model, now)
    if parts is None:
        return {}
    total, weight, have = parts
    vecs = load_vectors(conn, embed_model, ids)
    out = {}
    for vid, v in vecs.items():
        w = weight.get(vid, 0.0)
        t = total if w == 0 or vid not in have else [a - w * b for a, b in zip(total, v)]
        n = math.sqrt(sum(a * a for a in t))
        if n > 1e-9:
            out[vid] = dot([a / n for a in t], v)
    return out


def train(conn: sqlite3.Connection, embed_model: str | None = None, now: int | None = None) -> dict:
    """Train both models, check them on the newest fifth of the log, store them. Returns what happened (also the status)."""
    now = now if now is not None else int(time.time())
    try:
        from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
        from sklearn.metrics import roc_auc_score
    except ImportError:
        return {"trained": False, "why": "scikit-learn is not installed"}
    X, y, frac, _times = build_dataset(conn, embed_model, now)
    if len(X) < MIN_IMPRESSIONS or sum(y) < MIN_CLICKS:
        return {"trained": False, "why": f"not enough yet ({len(X)} impressions, {sum(y)} opened)"}

    def fit(Xs, ys):
        return HistGradientBoostingClassifier(max_depth=4, learning_rate=0.06, max_iter=150, l2_regularization=1.0,
                                              min_samples_leaf=20, random_state=0).fit(Xs, ys)

    cut = int(len(X) * 0.8)
    auc = None
    if sum(y[:cut]) >= 10 and 0 < sum(y[cut:]) < len(y[cut:]):
        auc = float(roc_auc_score(y[cut:], fit(X[:cut], y[:cut]).predict_proba(X[cut:])[:, 1]))
    click = fit(X, y)
    wx = [x for x, fr in zip(X, frac) if fr is not None]
    wy = [fr for fr in frac if fr is not None]
    watch = None
    if len(wy) >= MIN_WATCH_SAMPLES:
        watch = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.06, max_iter=100, min_samples_leaf=10,
                                              random_state=0).fit(wx, wy)
    importance = {}
    try:
        from sklearn.inspection import permutation_importance
        sample = list(range(0, len(X), max(1, len(X) // 3000)))
        r = permutation_importance(click, [X[i] for i in sample], [y[i] for i in sample], n_repeats=3, random_state=0,
                                   scoring="roc_auc")
        importance = {n: round(float(v), 4) for n, v in sorted(zip(FEATURES, r.importances_mean), key=lambda t: -t[1])[:8] if v > 0}
    except Exception:  # noqa: BLE001 - importances are only for display
        pass
    active = auc is not None and auc >= MIN_AUC
    meta = {"mean_watch": (sum(wy) / len(wy)) if wy else 0.5, "watch_samples": len(wy), "importance": importance, "features": list(FEATURES)}
    conn.execute(
        "INSERT INTO ranker_model(id, trained_at, samples, clicks, auc, active, meta, blob) VALUES (1,?,?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET trained_at=excluded.trained_at, samples=excluded.samples, clicks=excluded.clicks,"
        " auc=excluded.auc, active=excluded.active, meta=excluded.meta, blob=excluded.blob",
        (now, len(X), sum(y), auc, 1 if active else 0, json.dumps(meta), pickle.dumps((click, watch))))
    log.info("ranker trained on %d impressions (%d opened): AUC %s, %s", len(X), sum(y),
             "n/a" if auc is None else f"{auc:.3f}", "in use" if active else "not used (too close to chance)")
    return {"trained": True, "samples": len(X), "clicks": sum(y), "auc": auc, "active": active, "importance": importance}
