"""SQL queries for yield, failing tests, trends and process capability."""

import math
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    """How well a test fits between its limits.

    cpk uses the spread inside single wafers (short term).
    ppk uses the spread of the whole lot (long term), so drift lowers it.
    """

    test: str
    unit: str
    mean: float
    lower: float | None
    upper: float | None
    sigma_within: float
    sigma_total: float
    cpk: float | None
    ppk: float | None


def lots(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT lot, MIN(source) AS source, COUNT(*) AS wafers
        FROM wafers GROUP BY lot ORDER BY lot
        """
    ).fetchall()


def lot_yield(conn: sqlite3.Connection, lot: str) -> sqlite3.Row:
    """Number of dies, passing dies and the yield in percent for one lot."""
    row: sqlite3.Row = conn.execute(
        """
        SELECT COUNT(*) AS dies,
               SUM(NOT failed) AS passed,
               100.0 * AVG(NOT failed) AS yield_pct
        FROM die_results WHERE lot = ?
        """,
        (lot,),
    ).fetchone()
    return row


def wafer_yield(conn: sqlite3.Connection, lot: str) -> list[sqlite3.Row]:
    """The same per wafer, in the order the wafers were tested."""
    return conn.execute(
        """
        SELECT wafer, COUNT(*) AS dies, SUM(NOT failed) AS passed,
               100.0 * AVG(NOT failed) AS yield_pct
        FROM die_results WHERE lot = ?
        GROUP BY wafer_id ORDER BY MIN(tested_at)
        """,
        (lot,),
    ).fetchall()


def failing_tests(conn: sqlite3.Connection, lot: str) -> list[sqlite3.Row]:
    """Failures per test, worst first.

    only_failure counts dies that would pass if this one test were fixed.
    """
    return conn.execute(
        """
        SELECT r.test, COUNT(*) AS measured, SUM(r.failed) AS failures,
               SUM(r.failed AND d.failed_tests = 1) AS only_failure,
               100.0 * AVG(r.failed) AS fail_pct
        FROM results AS r
        JOIN die_results AS d USING (die_id)
        WHERE r.lot = :lot AND d.lot = :lot
        GROUP BY r.test_id ORDER BY failures DESC, r.test
        """,
        {"lot": lot},
    ).fetchall()


def wafer_means(conn: sqlite3.Connection, lot: str) -> list[sqlite3.Row]:
    """Mean of every test on every wafer, in time order. Used to look for drift."""
    return conn.execute(
        """
        SELECT test, unit, wafer, AVG(value) AS mean, MIN(tested_at) AS tested_at
        FROM results WHERE lot = ?
        GROUP BY test_id, wafer_id ORDER BY test, MIN(tested_at)
        """,
        (lot,),
    ).fetchall()


def wafer_map(conn: sqlite3.Connection, lot: str, wafer: str, test: str) -> list[sqlite3.Row]:
    """Position, value and result of every die on one wafer for one test."""
    return conn.execute(
        """
        SELECT r.part, r.x, r.y, r.value, r.unit, r.failed, d.failed AS die_failed
        FROM results AS r JOIN die_results AS d USING (die_id)
        WHERE r.lot = :lot AND r.wafer = :wafer AND r.test = :test
          AND d.lot = :lot AND d.wafer = :wafer AND r.x IS NOT NULL
        ORDER BY r.y, r.x
        """,
        {"lot": lot, "wafer": wafer, "test": test},
    ).fetchall()


def capability_index(
    mean: float, sigma: float, lower: float | None, upper: float | None
) -> float | None:
    """Distance from the mean to the nearest limit, divided by three sigma."""
    if sigma <= 0:
        return None
    distances = []
    if lower is not None:
        distances.append(mean - lower)
    if upper is not None:
        distances.append(upper - mean)
    return min(distances) / (3 * sigma) if distances else None


def capability(conn: sqlite3.Connection, lot: str) -> list[Capability]:
    """Cpk and Ppk for every test of a lot."""
    rows = conn.execute(
        """
        WITH with_means AS (
            SELECT test, unit, lower_limit, upper_limit, value, wafer_id,
                   AVG(value) OVER (PARTITION BY test_id) AS lot_mean,
                   AVG(value) OVER (PARTITION BY test_id, wafer_id) AS wafer_mean
            FROM results WHERE lot = ?
        )
        SELECT test, unit, lower_limit, upper_limit,
               COUNT(*) AS n,
               COUNT(DISTINCT wafer_id) AS wafers,
               AVG(value) AS mean,
               SUM((value - lot_mean) * (value - lot_mean)) AS total_squares,
               SUM((value - wafer_mean) * (value - wafer_mean)) AS within_squares
        FROM with_means GROUP BY test
        HAVING COUNT(DISTINCT value) > 2   -- a 0/1 pass flag has no useful Cpk
        ORDER BY test
        """,
        (lot,),
    ).fetchall()
    result = []
    for r in rows:
        if r["n"] <= r["wafers"]:
            continue  # not enough values to estimate a spread
        within = math.sqrt(r["within_squares"] / (r["n"] - r["wafers"]))
        total = math.sqrt(r["total_squares"] / (r["n"] - 1))
        limits = (r["lower_limit"], r["upper_limit"])
        result.append(
            Capability(
                r["test"], r["unit"], r["mean"], *limits, within, total,
                cpk=capability_index(r["mean"], within, *limits),
                ppk=capability_index(r["mean"], total, *limits),
            )
        )  # fmt: skip
    return result
