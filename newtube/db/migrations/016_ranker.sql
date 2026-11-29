-- The learned ranker for Home (ml/ranker.py): one row, replaced each time it is retrained. `blob` is a pickle of the
-- two scikit-learn models, written and read only by this program. `active` is 0 when the held-out check was not good
-- enough, in which case Home keeps using the hand-weighted formula.
CREATE TABLE ranker_model (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    trained_at INTEGER NOT NULL,
    samples    INTEGER NOT NULL,
    clicks     INTEGER NOT NULL,
    auc        REAL,
    active     INTEGER NOT NULL,
    meta       TEXT NOT NULL,
    blob       BLOB NOT NULL
);
