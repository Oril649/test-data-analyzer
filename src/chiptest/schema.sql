-- One row per wafer, test, die and measurement. Names are stored once and
-- referenced by id, so a measurement row stays small.

CREATE TABLE IF NOT EXISTS wafers (
    wafer_id INTEGER PRIMARY KEY,
    lot      TEXT NOT NULL,
    name     TEXT NOT NULL,
    source   TEXT NOT NULL,          -- where the data comes from, e.g. 'made-up'
    UNIQUE (lot, name)
);

CREATE TABLE IF NOT EXISTS tests (
    test_id     INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    unit        TEXT NOT NULL,
    lower_limit REAL,                -- NULL means: no lower limit
    upper_limit REAL                 -- NULL means: no upper limit
);

CREATE TABLE IF NOT EXISTS dies (
    die_id   INTEGER PRIMARY KEY,
    wafer_id INTEGER NOT NULL REFERENCES wafers (wafer_id),
    part     TEXT NOT NULL,
    x        INTEGER,                -- NULL when the position is unknown
    y        INTEGER,
    UNIQUE (wafer_id, part)
);

CREATE TABLE IF NOT EXISTS measurements (
    die_id    INTEGER NOT NULL REFERENCES dies (die_id),
    test_id   INTEGER NOT NULL REFERENCES tests (test_id),
    value     REAL NOT NULL,
    tested_at TEXT NOT NULL,         -- ISO 8601, so text order is time order
    PRIMARY KEY (die_id, test_id)
) WITHOUT ROWID;

-- Every measurement with its names and a pass/fail result.
-- A value exactly on a limit passes.
CREATE VIEW IF NOT EXISTS results AS
SELECT
    w.lot, w.wafer_id, w.name AS wafer,
    d.die_id, d.part, d.x, d.y,
    t.test_id, t.name AS test, t.unit, t.lower_limit, t.upper_limit,
    m.value, m.tested_at,
    (t.lower_limit IS NOT NULL AND m.value < t.lower_limit)
      OR (t.upper_limit IS NOT NULL AND m.value > t.upper_limit) AS failed
FROM measurements AS m
JOIN dies   AS d USING (die_id)
JOIN wafers AS w USING (wafer_id)
JOIN tests  AS t USING (test_id);

-- One row per die. A die passes only if it passes every test.
CREATE VIEW IF NOT EXISTS die_results AS
SELECT lot, wafer_id, wafer, die_id, part, x, y,
       MAX(failed) AS failed,
       SUM(failed) AS failed_tests,
       MIN(tested_at) AS tested_at
FROM results
GROUP BY die_id;
