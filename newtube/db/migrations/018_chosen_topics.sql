-- Topics YOU picked in Settings: Discovery searches them more often, with a fresh angle each time, and Home gives their
-- videos a bonus (and the learned ranker sees "you picked this").
CREATE TABLE chosen_topics (
    topic    TEXT PRIMARY KEY,
    added_at INTEGER NOT NULL
);
ALTER TABLE discovery_topics ADD COLUMN searches INTEGER NOT NULL DEFAULT 0;     -- how often it was searched (picks the angle)
