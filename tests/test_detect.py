import math
import random

import pytest

from chiptest.detect import Settings, build_scores, detect, find_clusters, find_outliers, fit_line
from chiptest.load import load_measurements
from conftest import make

SETTINGS = Settings(5.0, 2.0, 3, 4, 4.0)  # fixed, so tuning cannot break the tests


def grid(changes=None, wafer="W1", seed=1, time="2025-01-01T00:00:00", offset=0.0):
    """A 9 x 9 wafer with values near 5 (sigma 0.1). `changes` adds to chosen dies."""
    rng = random.Random(seed)
    changes = changes or {}
    return [
        make(
            5 + offset + max(-0.15, min(0.15, rng.gauss(0, 0.1))) + changes.get((x, y), 0),
            f"{x},{y}", wafer, x=x, y=y, time=time,
        )
        for x in range(9)
        for y in range(9)
    ]  # fmt: skip


def test_scores_match_a_hand_calculation(conn):
    load_measurements(conn, [make(v, f"D{v}") for v in range(1, 9)])
    build_scores(conn, "L1")
    scores = {r["part"]: r["score"] for r in conn.execute("SELECT * FROM scores")}
    # Values 1..8: median 4.5, q1 = 2, q3 = 6, so sigma = 4 / 1.349
    assert scores["D8"] == pytest.approx((8 - 4.5) / (4 / 1.349))


def test_single_bad_die_is_an_outlier_and_not_a_cluster(conn):
    load_measurements(conn, grid({(4, 4): 2.0}))
    found = detect(conn, "L1", SETTINGS)
    assert [(o.wafer, o.part) for o in found.outliers] == [("W1", "4,4")]
    assert found.clusters == []


def test_neighbouring_bad_dies_are_one_cluster_and_not_outliers(conn):
    block = {(x, y): -2.0 for x in (3, 4, 5) for y in (3, 4, 5)}
    load_measurements(conn, grid(block))
    found = detect(conn, "L1", SETTINGS)
    assert len(found.clusters) == 1
    assert set(found.clusters[0].parts) == {f"{x},{y}" for x, y in block}
    assert found.clusters[0].mean_score < 0
    assert found.outliers == []


def test_high_and_low_neighbours_do_not_form_a_cluster(conn):
    block = {(x, y): 2.0 if (x + y) % 2 else -2.0 for x in (3, 4) for y in (3, 4)}
    load_measurements(conn, grid(block))
    build_scores(conn, "L1")
    assert find_clusters(conn, SETTINGS) == []
    assert len(find_outliers(conn, SETTINGS, [])) == 4


def test_scattered_bad_dies_do_not_form_a_cluster(conn):
    load_measurements(conn, grid({(0, 0): 2.0, (8, 0): 2.0, (0, 8): 2.0, (8, 8): 2.0}))
    found = detect(conn, "L1", SETTINGS)
    assert found.clusters == []
    assert len(found.outliers) == 4


def test_steady_change_over_wafers_is_drift(conn):
    for i in range(10):
        load_measurements(
            conn, grid(wafer=f"W{i}", seed=i, time=f"2025-01-{i + 1:02d}T00:00:00", offset=0.05 * i)
        )
    (drift,) = detect(conn, "L1", SETTINGS).drifts
    assert drift.total_change == pytest.approx(0.45, abs=0.05)


def test_stable_wafers_give_no_drift(conn):
    for i in range(10):
        load_measurements(conn, grid(wafer=f"W{i}", seed=i, time=f"2025-01-{i + 1:02d}T00:00:00"))
    assert detect(conn, "L1", SETTINGS).drifts == []


def test_fit_line():
    slope, t = fit_line([1, 2, 4])  # by hand: slope 1.5, standard error sqrt(1/12)
    assert slope == pytest.approx(1.5)
    assert t == pytest.approx(1.5 / math.sqrt(1 / 12))
    assert fit_line([1, 2, 3]) == (1.0, math.inf)
    assert fit_line([3, 3, 3]) == (0.0, 0.0)
    assert fit_line([1, 2]) == (0.0, 0.0)


def test_values_without_spread_or_position_do_not_crash(conn):
    load_measurements(conn, [make(5, f"D{i}", x=None, y=None) for i in range(20)])
    found = detect(conn, "L1", SETTINGS)
    assert (found.outliers, found.clusters, found.drifts) == ([], [], [])
