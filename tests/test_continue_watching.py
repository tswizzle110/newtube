"""Mark as watched: a half-watched video can be finished from its card on Home."""
from newtube.db.connection import connect, migrate
from newtube.db.queries import continue_watching as cw
from newtube.recommend.baseline import recommend


def test_mark_watched_finishes_it_and_it_stops_being_recommended(tmp_path):
    conn = connect(tmp_path / "t.db"); migrate(conn)
    conn.execute("INSERT INTO channels(id,title,created_at) VALUES ('UCaaaaaaaaaaaaaaaaaaaaaa','A',1)")
    conn.execute("INSERT INTO subscriptions VALUES ('UCaaaaaaaaaaaaaaaaaaaaaa',1)")
    conn.execute("INSERT INTO videos(id,channel_id,title,published_at,duration,first_seen_at) VALUES ('half0000001','UCaaaaaaaaaaaaaaaaaaaaaa','t',1799900000,600,1)")
    conn.execute("INSERT INTO video_progress(video_id,position,duration,completed,updated_at) VALUES ('half0000001',300,600,0,1799990000)")
    conn.execute("INSERT INTO watch_sessions(id,video_id,started_at,max_position,duration) VALUES ('s','half0000001',1799990000,300,600)")
    assert [r.video["id"] for r in recommend(conn, now=1800000000)] == ["half0000001"]
    assert cw.mark_watched(conn, "half0000001") is True
    assert recommend(conn, now=1800000000) == []
    assert cw.mark_watched(conn, "nothing00001") is False
