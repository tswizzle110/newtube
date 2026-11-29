-- Discovery: videos found by searching YouTube for a TOPIC (not tied to anything you watched), so Home can branch out.
-- `kind` is 'near' (a tag from videos you watched) or 'far' (a broad topic from the built-in list).
CREATE TABLE discovery_topics (
    topic          TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,
    last_search_at INTEGER,
    found          INTEGER NOT NULL DEFAULT 0,
    blocked        INTEGER NOT NULL DEFAULT 0       -- "not interested in this topic"
);
CREATE TABLE discovered (
    video_id TEXT PRIMARY KEY,
    topic    TEXT NOT NULL,
    found_at INTEGER NOT NULL
);
CREATE INDEX discovered_topic ON discovered(topic);
