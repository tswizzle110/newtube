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


# ---- topics you pick ------------------------------------------------------------------------------------

def test_chosen_topics_are_searched_and_each_repeat_has_a_new_angle(conn):
    conn.execute("INSERT INTO chosen_topics(topic, added_at) VALUES ('woodworking', 1)")
    ex = FakeEx([vs(i) for i in range(1, 4)])
    d = dz.Discovery(conn, ex, rng=random.Random(0))
    seen = []
    for k in range(4):
        # (searched every 3 days at most, so walk the clock forward)
        run(d.step(50, NOW + k * 4 * dz.DAY))
        seen.append(ex.queries[-1])
    chosen_queries = [q for q in seen if q.startswith("woodworking")]
    assert len(set(chosen_queries)) == len(chosen_queries) and len(chosen_queries) >= 1


def test_about_half_the_searches_go_to_chosen_topics(conn):
    conn.execute("INSERT INTO chosen_topics(topic, added_at) VALUES ('woodworking', 1)")
    rng = random.Random(11)
    picks = [dz.pick_topic(conn, NOW, rng) for _ in range(300)]
    share = sum(1 for p in picks if p[1] == "chosen") / len(picks)
    assert 0.4 < share < 0.65


def test_videos_of_a_chosen_topic_get_a_bonus_and_a_bigger_share_of_the_page(conn):
    sub(conn, A)
    for i in range(30):
        video(conn, f"sub{i:08d}a", A, age_days=0.1 + i * 0.05)
    _found(conn, 8, topic="astronomy")
    plain = [x for x in recommend(conn, now=NOW, limit=20) if x.video.get("topic")]
    conn.execute("INSERT INTO chosen_topics(topic, added_at) VALUES ('astronomy', 1)")
    picked = recommend(conn, now=NOW, limit=20)
    ex = [x for x in picked if x.video.get("topic")]
    assert len(ex) > len(plain)
    assert any(r.label == "A topic you picked" for r in ex[0].reasons)


def test_a_chosen_topic_is_never_blocked_by_an_old_block(conn):
    conn.execute("INSERT INTO events(ts,type,payload) VALUES (1,'dont_recommend_topic','{\"topic\": \"chess\"}')")
    conn.execute("INSERT INTO chosen_topics(topic, added_at) VALUES ('chess', 1)")
    assert ("chess", "chosen") in dz.candidate_topics(conn, NOW)


def test_the_search_clock_is_independent_and_follows_the_cap(conn):
    from newtube.config import Settings
    from newtube.jobs.scheduler import Scheduler
    s = Scheduler(Settings(discovery_daily_cap=8), conn, http=None, extractor=FakeEx([]), rand=lambda: 0.5)
    assert s.discovery_wait(NOW) == 20.0                                  # never searched: due almost at once
    conn.execute("INSERT INTO events(ts,type) VALUES (?,?)", (NOW - 60, "discovery_search"))
    assert 590 <= s.discovery_wait(NOW) <= 600                           # 3 hours to go: re-checked every 10 minutes
    conn.execute("UPDATE events SET ts = ? WHERE type='discovery_search'", (NOW - 4 * 3600,))
    assert s.discovery_wait(NOW) == 20.0                                  # overdue
    assert Scheduler(Settings(discovery_daily_cap=0), conn, http=None, extractor=FakeEx([])).discovery_wait(NOW) == 600.0
