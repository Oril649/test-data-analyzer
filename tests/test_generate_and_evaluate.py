import pytest

from chiptest import evaluate
from chiptest.detect import Drift, Outlier
from chiptest.evaluate import CLEAN_SEEDS, TEST_SEEDS, TUNING_SEEDS, Score, compare, wilson
from chiptest.generate import SOURCE, Fault, generate_lot


def test_same_seed_gives_same_lot_and_other_seed_does_not():
    assert generate_lot(1) == generate_lot(1)
    assert generate_lot(1) != generate_lot(2)


def test_every_row_is_labelled_as_made_up():
    rows, truth = generate_lot(1)
    assert {row.source for row in rows} == {SOURCE} == {"made-up"}
    assert all(row.lot.startswith("MADEUP") for row in rows)
    assert truth


def test_clean_lot_has_no_faults():
    assert generate_lot(1, faults=False)[1] == []


def test_outliers_and_clusters_never_overlap():
    for seed in range(3):
        truth = generate_lot(seed)[1]
        places = [(f.wafer, f.test, p) for f in truth for p in f.parts]
        assert len(places) == len(set(places))


def test_seed_groups_do_not_overlap():
    groups = [set(TUNING_SEEDS), set(TEST_SEEDS), set(CLEAN_SEEDS)]
    assert len(set.union(*groups)) == sum(len(group) for group in groups)


def test_compare_counts_found_missed_and_false():
    truth = [
        Fault("outlier", "volt", 4.5, "W1", ["D1"]),
        Fault("outlier", "volt", 9.0, "W1", ["D2"]),
        Fault("drift", "volt", 1.0),  # another kind, must be ignored
    ]
    reports = [Outlier("W1", "volt", "D2", 0, 9), Outlier("W2", "volt", "D1", 0, 9)]
    score = compare("outlier", truth, reports)
    assert (score.found, score.missed, score.false) == (1, 1, 1)
    assert score.by_size == {("8-10", True): 1, ("4-5", False): 1}
    assert (score.precision, score.recall, score.f1) == (0.5, 0.5, 0.5)


def test_drift_in_the_wrong_direction_is_a_false_alarm():
    score = compare("drift", [Fault("drift", "volt", 1.0)], [Drift("volt", -1.0, -9.0)])
    assert (score.found, score.missed, score.false) == (0, 1, 1)


def test_two_reports_cannot_both_match_one_fault():
    truth = [Fault("outlier", "volt", 5, "W1", ["D1"])]
    score = compare("outlier", truth, [Outlier("W1", "volt", "D1", 0, 5)] * 2)
    assert (score.found, score.false) == (1, 1)


def test_empty_score_is_zero():
    assert (Score().precision, Score().recall, Score().f1) == (0, 0, 0)


def test_wilson_interval():
    low, high = wilson(8, 10)  # known textbook result: 0.490 to 0.943
    assert (low, high) == (pytest.approx(0.490, abs=0.001), pytest.approx(0.943, abs=0.001))
    assert wilson(0, 0) == (0.0, 1.0)


def test_small_evaluation_runs_end_to_end(tmp_path):
    result = evaluate.evaluate(seeds=[300], clean_seeds=[301], workers=1)
    evaluate.save(result, tmp_path)
    assert "| outlier |" in (tmp_path / "evaluation.md").read_text()
    injected = generate_lot(300)[1]
    for kind in evaluate.KINDS:
        numbers = result["kinds"][kind]
        assert numbers["found"] + numbers["missed"] == sum(f.kind == kind for f in injected)
