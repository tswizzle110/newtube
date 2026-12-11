"""Settings → Status and tools: one status payload and a few local buttons."""
from tests.test_api import env  # noqa: F401  (a fixture)


def test_status_has_every_section(env):
    client, ctx, _ex, _seen = env
    r = client.get("/api/tools")
    assert r.status_code == 200
    d = r.json()
    for key in ("versions", "ranker", "discovery", "backfill", "backups", "embeddings", "privacy", "commands"):
        assert key in d, key
    assert any(cmd.startswith("uv run newtube serve") for _what, cmd in d["commands"])
    assert d["ranker"]["trained"] is False and d["discovery"]["cap"] >= 0


def test_train_without_enough_log_says_why(env):
    client, ctx, _ex, _seen = env
    out = client.post("/api/tools/ranker/train").json()
    assert out["trained"] is False and "not enough" in out["why"]


def test_backup_button_saves_a_copy(env):
    client, ctx, _ex, _seen = env
    out = client.post("/api/tools/backup").json()
    assert out["path"].endswith(".db")
    assert client.get("/api/tools").json()["backups"]["items"]


def test_blocked_topics_can_be_allowed_again(env):
    client, ctx, _ex, _seen = env
    ctx.conn.execute("INSERT INTO events(ts,type,payload) VALUES (1,'dont_recommend_topic','{\"topic\": \"chess\"}')")
    assert client.get("/api/tools").json()["discovery"]["blocked"] == ["chess"]
    assert client.post("/api/tools/topic/unblock", json={"topic": "chess"}).json()["blocked"] == []
    assert client.post("/api/tools/topic/unblock", json={}).status_code == 400


def test_topics_api_saves_validates_and_lifts_blocks(env):
    client, ctx, _ex, _seen = env
    ctx.conn.execute("INSERT INTO events(ts,type,payload) VALUES (1,'dont_recommend_topic','{\"topic\": \"chess\"}')")
    d = client.get("/api/topics").json()
    assert d["chosen"] == [] and "woodworking" in d["suggested"] and d["blocked"] == ["chess"]
    out = client.put("/api/topics", json={"chosen": ["Chess ", "woodworking", "chess", "Baking  Bread"]}).json()
    assert out["chosen"] == ["chess", "woodworking", "baking bread"] and out["blocked"] == []      # picking lifts the block
    assert client.put("/api/topics", json={"chosen": ["<script>"]}).status_code == 400
    assert client.put("/api/topics", json={"chosen": ["t%d" % i + "x" for i in range(41)]}).status_code == 400
    assert client.put("/api/topics", json={"chosen": "x"}).status_code == 400
    assert client.put("/api/topics", json={"chosen": []}).json()["chosen"] == []
