"""Find three kinds of faults: single outliers, clusters on a wafer, and drift."""

import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from chiptest import analysis


@dataclass(frozen=True)
class Settings:
    """Detection limits. Chosen with `chiptest tune` on seeds 0-19 only."""

    outlier_score: float = 4.0  # flag a die this many robust sigmas from the median
    cluster_score: float = 1.5  # a die this far away can be part of a cluster
    cluster_neighbours: int = 3  # and it needs this many neighbours like it
    cluster_dies: int = 4  # report a cluster with at least this many such dies
    drift_t: float = 3.0  # flag a slope this many standard errors from zero


@dataclass(frozen=True)
class Outlier:
    wafer: str
    test: str
    part: str
    value: float
    score: float


@dataclass(frozen=True)
class Cluster:
    wafer: str
    test: str
    parts: list[str]
    mean_score: float


@dataclass(frozen=True)
class Drift:
    test: str
    total_change: float  # fitted change from first to last wafer, in the test's unit
    t: float


# Median and quartiles are used because a few bad dies hardly move them.
# For normal data, (q3 - q1) / 1.349 equals the standard deviation.
SCORES_SQL = """
CREATE TEMP TABLE scores AS
WITH ranked AS (
    SELECT wafer_id, wafer, test_id, test, part, x, y, value,
           ROW_NUMBER() OVER (PARTITION BY wafer_id, test_id ORDER BY value) AS position,
           COUNT(*) OVER (PARTITION BY wafer_id, test_id) AS n
    FROM results WHERE lot = ?
),
quartiles AS (
    SELECT wafer_id, test_id,
           AVG(CASE WHEN position IN ((n + 1) / 2, (n + 2) / 2) THEN value END) AS median,
           MIN(CASE WHEN position >= 0.25 * n THEN value END) AS q1,
           MIN(CASE WHEN position >= 0.75 * n THEN value END) AS q3
    FROM ranked GROUP BY wafer_id, test_id
)
SELECT wafer_id, wafer, test_id, test, part, x, y, value,
       (value - median) / ((q3 - q1) / 1.349) AS score
FROM ranked JOIN quartiles USING (wafer_id, test_id)
WHERE q3 > q1
"""

# Self-join: compare each unusual die with the unusual dies next to it.
CLUSTER_SQL = """
WITH unusual AS (
    SELECT * FROM scores WHERE ABS(score) >= :score
)
SELECT a.wafer, a.test, a.part, a.x, a.y, a.score
FROM unusual AS a
JOIN unusual AS b
  ON  b.wafer_id = a.wafer_id AND b.test_id = a.test_id
  AND b.x BETWEEN a.x - 1 AND a.x + 1
  AND b.y BETWEEN a.y - 1 AND a.y + 1
  AND b.part <> a.part
  AND a.score * b.score > 0          -- both high or both low
GROUP BY a.wafer_id, a.test_id, a.part
HAVING COUNT(*) >= :neighbours
ORDER BY a.wafer, a.test, a.part
"""


def build_scores(conn: sqlite3.Connection, lot: str) -> None:
    """Give every die a robust score, compared with its own wafer."""
    conn.execute("DROP TABLE IF EXISTS temp.scores")
    conn.execute(SCORES_SQL, (lot,))
    conn.execute("CREATE INDEX temp.scores_place ON scores (wafer_id, test_id, x, y)")


def find_clusters(conn: sqlite3.Connection, settings: Settings) -> list[Cluster]:
    """Groups of neighbouring dies that are all high or all low. Needs build_scores."""
    groups: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    parameters = {"score": settings.cluster_score, "neighbours": settings.cluster_neighbours}
    for row in conn.execute(CLUSTER_SQL, parameters):
        groups[row["wafer"], row["test"]].append(row)
    return [
        Cluster(wafer, test, [r["part"] for r in rows], sum(r["score"] for r in rows) / len(rows))
        for (wafer, test), rows in groups.items()
        if len(rows) >= settings.cluster_dies
    ]


def find_outliers(
    conn: sqlite3.Connection, settings: Settings, clusters: list[Cluster]
) -> list[Outlier]:
    """Single dies far from the rest of their wafer. Needs build_scores.

    Dies inside a reported cluster, or next to it, belong to that cluster.
    """
    rows = conn.execute(
        "SELECT * FROM scores WHERE ABS(score) >= ? ORDER BY ABS(score) DESC",
        (settings.outlier_score,),
    ).fetchall()
    near_cluster = _parts_near_clusters(conn, clusters)
    return [
        Outlier(r["wafer"], r["test"], r["part"], r["value"], r["score"])
        for r in rows
        if (r["wafer"], r["test"], r["part"]) not in near_cluster
    ]


def _parts_near_clusters(
    conn: sqlite3.Connection, clusters: list[Cluster]
) -> set[tuple[str, str, str]]:
    near = set()
    for cluster in clusters:
        rows = conn.execute(
            "SELECT part, x, y FROM scores WHERE wafer = ? AND test = ?",
            (cluster.wafer, cluster.test),
        ).fetchall()
        members = set(cluster.parts)
        places = {
            (r["x"] + dx, r["y"] + dy)
            for r in rows
            if r["part"] in members
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        }
        near |= {
            (cluster.wafer, cluster.test, r["part"]) for r in rows if (r["x"], r["y"]) in places
        }
    return near


def fit_line(values: list[float]) -> tuple[float, float]:
    """Least-squares slope over 0, 1, 2, ... and its t value (slope / standard error)."""
    n = len(values)
    if n < 3:
        return 0.0, 0.0
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    spread_x = sum((x - mean_x) ** 2 for x in range(n))
    slope = sum((x - mean_x) * (y - mean_y) for x, y in enumerate(values)) / spread_x
    leftover = sum((y - mean_y - slope * (x - mean_x)) ** 2 for x, y in enumerate(values))
    error = math.sqrt(leftover / (n - 2) / spread_x)
    if error == 0:
        return slope, math.copysign(math.inf, slope) if slope else 0.0
    return slope, slope / error


def find_drift(conn: sqlite3.Connection, lot: str, settings: Settings) -> list[Drift]:
    """Tests whose wafer mean moves steadily up or down during the lot."""
    means_by_test: dict[str, list[float]] = defaultdict(list)
    for row in analysis.wafer_means(conn, lot):
        means_by_test[row["test"]].append(row["mean"])
    found = []
    for test, means in means_by_test.items():
        slope, t = fit_line(means)
        if abs(t) >= settings.drift_t:
            found.append(Drift(test, slope * (len(means) - 1), t))
    return found


@dataclass(frozen=True)
class Findings:
    outliers: list[Outlier]
    clusters: list[Cluster]
    drifts: list[Drift]


def detect(conn: sqlite3.Connection, lot: str, settings: Settings | None = None) -> Findings:
    """Run all three detectors on one lot."""
    settings = settings or Settings()
    build_scores(conn, lot)
    clusters = find_clusters(conn, settings)
    return Findings(
        outliers=find_outliers(conn, settings, clusters),
        clusters=clusters,
        drifts=find_drift(conn, lot, settings),
    )
