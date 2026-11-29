-- The videos at the top of Home as last shown (best first). Background lookups of missing dates/channels only bother with
-- these: a video nobody is about to be shown is not worth a request.
CREATE TABLE feed_wanted (
    video_id TEXT PRIMARY KEY,
    rank     INTEGER NOT NULL
);
