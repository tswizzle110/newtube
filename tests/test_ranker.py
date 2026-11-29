"""The learned ranker: trained on the impressions log, checked on held-out data, and only used when it beats chance."""
import random

from newtube.ml import ranker
from newtube.recommend.baseline import recommend
from tests.test_recommend import A, B, C, NOW, conn, sub, video  # noqa: F401


def make_log(conn, n=900, seed=1):
    """You open videos from channel A almost always and from B almost never, so a model should learn it."""
    rng = random.Random(seed)
    sub(conn, A); sub(conn, B)
    for i in range(60):
        video(conn, f"a{i:010d}x", A, age_days=1 + i % 20)
        video(conn, f"b{i:010d}x", B, age_days=1 + i % 20)
    for k in range(n):
        ts = NOW - (n - k) * 600
        ch, p_open = (A, 0.7) if rng.random() < 0.5 else (B, 0.03)
        vid = f"{'a' if ch == A else 'b'}{rng.randrange(60):010d}x"
        conn.execute("INSERT INTO impressions(ts,video_id,surface,position,request_id,clicked) VALUES (?,?,?,?,?,?)",
                     (ts, vid, "for_you", k % 12, f"r{k // 12}", 1 if rng.random() < p_open else 0))


def test_nothing_is_trained_without_enough_log(conn):
    sub(conn, A); video(conn, "a0000000001x", A)
    conn.execute("INSERT INTO impressions(ts,video_id,surface,clicked) VALUES (?,?,?,1)", (NOW - 10, "a0000000001x", "for_you"))
    out = ranker.train(conn, None, NOW)
    assert out["trained"] is False and ranker.load(conn) is None and not ranker.due(conn, NOW)


def test_it_learns_which_channel_you_open_and_passes_its_held_out_check(conn):
    make_log(conn)
    assert ranker.due(conn, NOW)
    out = ranker.train(conn, None, NOW)
    assert out["trained"] and out["active"] and out["auc"] > 0.65, out
    model = ranker.load(conn)
    good, bad = (ranker.vector(ranker.features(
        {"id": "x", "channel_id": c, "published_at": NOW - 2 * 86400, "duration": 600, "view_count": 5000, "subscribed": 1, "saved": 0},
        ts=NOW, affinity=0.5, related=0, taste=None, prior_unclicked=0, channel_shown=ch_shown, channel_clicked=ch_clicked,
        in_progress=0, discovered=False)) for c, ch_shown, ch_clicked in ((A, 400, 280), (B, 400, 12)))
    (p_good, _), (p_bad, _) = model.predict([good, bad])
    assert p_good > 1.5 * p_bad
    assert not ranker.due(conn, NOW + 60)                           # just trained: not again for a while


def test_a_model_no_better_than_chance_is_stored_but_not_used(conn):
    rng = random.Random(5)
    sub(conn, A)
    for i in range(40):
        video(conn, f"a{i:010d}x", A, age_days=2)
    for k in range(700):
        conn.execute("INSERT INTO impressions(ts,video_id,surface,position,clicked) VALUES (?,?,?,?,?)",
                     (NOW - (700 - k) * 300, f"a{rng.randrange(40):010d}x", "for_you", k % 10, 1 if rng.random() < 0.2 else 0))
    out = ranker.train(conn, None, NOW)
    assert out["trained"] and not out["active"]
    assert ranker.load(conn) is None
    assert ranker.status(conn)["active"] is False


def test_home_uses_the_model_and_says_so(conn):
    make_log(conn)
    for i in range(3):
        video(conn, f"newa{i:08d}x", A, age_days=8 + i); video(conn, f"newb{i:08d}x", B, age_days=8 + i)
    before = recommend(conn, now=NOW, limit=30)
    assert not any(r.learned for r in before)
    assert ranker.train(conn, None, NOW)["active"]
    out = recommend(conn, now=NOW, limit=30)
    assert out and all(r.learned for r in out)
    assert "Learned from what you open" in out[0].reasons[0].label
    ids = [r.video["id"] for r in out]
    first_a = min(i for i, v in enumerate(ids) if v.startswith("newa") or v.startswith("a"))
    first_b = min(i for i, v in enumerate(ids) if v.startswith("newb") or v.startswith("b"))
    assert first_a < first_b                                          # what you open comes before what you skip
