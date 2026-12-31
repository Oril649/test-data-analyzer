import statistics

import pytest

from chiptest import analysis
from chiptest.load import load_measurements
from conftest import make


def test_die_fails_if_one_test_fails_and_limits_are_inclusive(conn):
    load_measurements(
        conn,
        [
            make(10.0, "D1"),  # exactly on the limit: passes
            make(10.1, "D2"),  # too high
            make(5.0, "D2", test="amp"),
            make(-0.1, "D3"),  # too low
            make(5.0, "D4"),
        ],
    )
    total = analysis.lot_yield(conn, "L1")
    assert (total["dies"], total["passed"], total["yield_pct"]) == (4, 2, 50.0)


def test_missing_limit_never_fails(conn):
    load_measurements(conn, [make(1e9, upper=None), make(-1e9, "D2", test="amp", lower=None)])
    assert analysis.lot_yield(conn, "L1")["passed"] == 2


def test_wafer_yield_is_in_time_order(conn):
    load_measurements(
        conn,
        [
            make(99, wafer="W1", time="2025-01-02T00:00:00"),
            make(5, wafer="W2", time="2025-01-01T00:00:00"),
        ],
    )
    result = [(r["wafer"], r["yield_pct"]) for r in analysis.wafer_yield(conn, "L1")]
    assert result == [("W2", 100.0), ("W1", 0.0)]


def test_failing_tests_counts_dies_with_only_one_failure(conn):
    load_measurements(
        conn,
        [
            make(99, "D1"),
            make(99, "D1", test="amp"),  # D1 fails both tests
            make(99, "D2"),
            make(5, "D2", test="amp"),  # D2 fails only volt
        ],
    )
    result = [
        (r["test"], r["failures"], r["only_failure"]) for r in analysis.failing_tests(conn, "L1")
    ]
    assert result == [("volt", 2, 1), ("amp", 1, 0)]


@pytest.mark.parametrize(
    ("lower", "upper", "expected"),
    [(0, 10, 1.0), (None, 10, 7 / 3), (0, None, 1.0), (None, None, None), (4, 10, -1 / 3)],
)
def test_capability_index_uses_the_nearest_limit(lower, upper, expected):
    # mean 3, sigma 1. (3 - 0) / 3 = 1 to the lower limit, (10 - 3) / 3 to the upper.
    result = analysis.capability_index(3, 1, lower, upper)
    assert result == (pytest.approx(expected) if expected is not None else None)


def test_capability_index_without_spread_is_undefined():
    assert analysis.capability_index(5, 0, 0, 10) is None


def test_cpk_ignores_wafer_shifts_but_ppk_does_not(conn):
    first, second = [4, 5, 6], [6, 7, 8]
    rows = [make(v, f"D{i}", "W1") for i, v in enumerate(first)]
    rows += [make(v, f"D{i}", "W2") for i, v in enumerate(second)]
    load_measurements(conn, rows)
    (result,) = analysis.capability(conn, "L1")
    assert result.mean == 6
    assert result.sigma_within == pytest.approx(1.0)  # each wafer has variance 1
    assert result.sigma_total == pytest.approx(statistics.stdev(first + second))
    assert result.cpk == pytest.approx(4 / 3)  # nearest limit is 10
    assert result.ppk < result.cpk


def test_wafer_map_leaves_out_dies_without_position(conn):
    load_measurements(conn, [make(1, "D1", x=2, y=-3), make(1, "D2", x=None, y=None)])
    rows = analysis.wafer_map(conn, "L1", "W1", "volt")
    assert [(r["part"], r["x"], r["y"]) for r in rows] == [("D1", 2, -3)]


def test_pass_flag_gets_no_capability(conn):
    load_measurements(conn, [make(i % 2, f"D{i}", lower=None, upper=0.5) for i in range(10)])
    assert analysis.capability(conn, "L1") == []
