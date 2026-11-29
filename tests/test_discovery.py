"""Discovery: topic searches that bring in subjects you have not been watching, and how Home shows them."""
import asyncio
import random

from newtube.extract.base import VideoSummary
from newtube.recommend.baseline import recommend
from newtube.services import discovery as dz
from tests.test_recommend import A, B, C, NOW, conn, event, sub, video  # noqa: F401


class FakeEx:
    def __init__(self, items):
        self.items, self.queries = items, []

    async def search(self, query, kind="video", limit=20, *, background=False, filters=None):
        self.queries.append(query)
        return self.items


def vs(i, channel=B, views=50_000, duration=900):
    return VideoSummary(id=f"disc{i:07d}x", title=f"video {i}", channel_id=channel, channel_title="Chan", duration=duration, view_count=views)


def run(c):
    return asyncio.run(c)


def test_a_step_searches_one_topic_and_stores_only_proper_videos(conn):
    ex = FakeEx([vs(1), vs(2, views=10), vs(3, duration=30), vs(4, channel=None)])
    d = dz.Discovery(conn, ex, rng=random.Random(1))
    assert run(d.step(5, NOW)) == "fetched"
    assert len(ex.queries) == 1
    rows = conn.execute("SELECT video_id, topic FROM discovered").fetchall()
    assert [r[0] for r in rows] == ["disc0000001x"]                    # no tiny view counts, no clips, no unknown channel
    assert conn.execute("SELECT last_search_at FROM discovery_topics").fetchone()[0] == NOW


def test_the_daily_cap_is_respected_and_zero_turns_it_off(conn):
    d = dz.Discovery(conn, FakeEx([vs(1)]), rng=random.Random(2))
    assert run(d.step(0, NOW)) == "idle"
    assert run(d.step(1, NOW)) == "fetched"
    assert run(d.step(1, NOW + 60)) == "capped"


def test_a_topic_is_not_searched_again_for_two_weeks_and_a_blocked_one_never(conn):
    first = dz.pick_topic(conn, NOW, random.Random(3))[0]
    conn.execute("INSERT INTO discovery_topics(topic, kind, last_search_at) VALUES (?,?,?)", (first, "far", NOW))
    assert first not in [t for t, _ in dz.candidate_topics(conn, NOW + 3600)]
    assert first in [t for t, _ in dz.candidate_topics(conn, NOW + 15 * dz.DAY)]
    event(conn, "dont_recommend_topic", None)
    conn.execute("UPDATE events SET payload = ? WHERE type='dont_recommend_topic'", ('{"topic": "%s"}' % first,))
    assert first not in [t for t, _ in dz.candidate_topics(conn, NOW + 99 * dz.DAY)]


def test_topics_you_open_are_searched_more_than_ones_you_ignore(conn):
    conn.execute("INSERT INTO discovered(video_id, topic, found_at) VALUES ('liked000001a','astronomy',1), ('dull00000001','chess',1)")
    for _ in range(12):
        conn.execute("INSERT INTO impressions(ts,video_id,surface,clicked) VALUES (?,?,?,0)", (NOW - 3600, "dull00000001", "for_you"))
    for _ in range(12):
        conn.execute("INSERT INTO impressions(ts,video_id,surface,clicked) VALUES (?,?,?,1)", (NOW - 3600, "liked000001a", "for_you"))
    wins = {"astronomy": 0, "chess": 0}
    dz_c = dz.candidate_topics
    only = [("astronomy", "far"), ("chess", "far")]
    dz.candidate_topics = lambda conn, now: only
    try:
        rng = random.Random(7)
        for _ in range(200):
            wins[dz.pick_topic(conn, NOW, rng)[0]] += 1
    finally:
        dz.candidate_topics = dz_c
    assert wins["astronomy"] > 3 * wins["chess"]


def _found(conn, n, topic="astronomy", channel=B):
    conn.execute("INSERT OR IGNORE INTO channels(id,title,created_at) VALUES (?,?,1)", (channel, "Chan"))
    for i in range(n):
        vid = f"disc{i:07d}x"
        conn.execute("INSERT INTO videos(id,channel_id,title,duration,view_count,first_seen_at) VALUES (?,?,?,900,50000,1)", (vid, channel, f"t{i}"))
        conn.execute("INSERT INTO discovered(video_id,topic,found_at) VALUES (?,?,?)", (vid, topic, NOW - 3600))


def test_home_has_exploring_cards_even_when_subscriptions_would_fill_it(conn):
    sub(conn, A)
    for i in range(30):
        video(conn, f"sub{i:08d}a", A, age_days=0.1 + i * 0.05)
    _found(conn, 6)
    out = recommend(conn, now=NOW, limit=20)
    ex = [x for x in out if x.video.get("topic")]
    assert len(ex) >= 3 and all(x.video["topic"] == "astronomy" for x in ex)
    assert any(r.label == "Exploring: astronomy" for r in ex[0].reasons)


def test_a_blocked_topic_disappears(conn):
    sub(conn, A)
    video(conn, "sub00000001a", A, age_days=1)
    _found(conn, 4)
    event(conn, "dont_recommend_topic", None)
    conn.execute("UPDATE events SET payload='{\"topic\": \"astronomy\"}' WHERE type='dont_recommend_topic'")
    assert not [x for x in recommend(conn, now=NOW) if x.video.get("topic")]


def test_refresh_with_a_new_seed_reshuffles_close_scores(conn):
    sub(conn, A)
    _found(conn, 12)
    a = [x.video["id"] for x in recommend(conn, now=NOW, seed=1)]
    b = [x.video["id"] for x in recommend(conn, now=NOW, seed=2)]
    assert sorted(a) == sorted(b) and a != b
