"""Measure how many injected faults the detectors find.

Two separate groups of made-up lots are used:
  seeds   0-19   to choose the settings (tuning)
  seeds 100-159  to measure the result (never used for tuning)
Seeds 200-219 are lots without faults. Everything reported there is a false alarm.
"""

import json
import math
import sqlite3
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import product
from pathlib import Path
from typing import Any

from chiptest import detect
from chiptest.detect import Settings
from chiptest.generate import Fault, generate_lot
from chiptest.load import connect, load_measurements

TUNING_SEEDS = range(0, 20)
TEST_SEEDS = range(100, 160)
CLEAN_SEEDS = range(200, 220)
KINDS = ("outlier", "cluster", "drift")
WORKERS = 1  # raise with --workers on a free machine

# Fault sizes are split into groups, to show where detection is weak.
SIZE_GROUPS: dict[str, list[tuple[float, float]]] = {
    "outlier": [(4, 5), (5, 6), (6, 8), (8, 10)],
    "cluster": [(1.5, 2), (2, 2.5), (2.5, 3), (3, 4)],
    "drift": [(0.3, 0.6), (0.6, 1), (1, 2), (2, 3)],
}


@dataclass
class Score:
    """Counts for one kind of fault."""

    found: int = 0  # injected and reported
    missed: int = 0  # injected, not reported
    false: int = 0  # reported, not injected
    by_size: Counter[tuple[str, bool]] = field(default_factory=Counter)
    false_by_test: Counter[str] = field(default_factory=Counter)

    def add(self, other: "Score") -> None:
        self.found += other.found
        self.missed += other.missed
        self.false += other.false
        self.by_size.update(other.by_size)
        self.false_by_test.update(other.false_by_test)

    @property
    def precision(self) -> float:
        """Share of the reports that are real faults."""
        return self.found / (self.found + self.false) if self.found + self.false else 0.0

    @property
    def recall(self) -> float:
        """Share of the real faults that were reported."""
        return self.found / (self.found + self.missed) if self.found + self.missed else 0.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0


def size_group(kind: str, size: float) -> str:
    for low, high in SIZE_GROUPS[kind]:
        if abs(size) < high:
            return f"{low}-{high}"
    low, high = SIZE_GROUPS[kind][-1]
    return f"{low}-{high}"


def matches(kind: str, fault: Fault, report: Any) -> bool:
    """Does this report point at this injected fault?"""
    if fault.test != report.test:
        return False
    if kind == "drift":
        same_direction: bool = fault.size * report.t > 0
        return same_direction
    if fault.wafer != report.wafer:
        return False
    if kind == "outlier":
        return bool(report.part in fault.parts)
    return bool(set(fault.parts) & set(report.parts))  # clusters must share a die


def compare(kind: str, truth: list[Fault], reports: Iterable[Any]) -> Score:
    """Match reports with injected faults, at most one report for each fault."""
    score = Score()
    open_faults = [fault for fault in truth if fault.kind == kind]
    for report in reports:
        match = next((fault for fault in open_faults if matches(kind, fault, report)), None)
        if match is None:
            score.false += 1
            score.false_by_test[report.test] += 1
        else:
            open_faults.remove(match)
            score.found += 1
            score.by_size[size_group(kind, match.size), True] += 1
    for fault in open_faults:
        score.missed += 1
        score.by_size[size_group(kind, fault.size), False] += 1
    return score


@dataclass
class PreparedLot:
    """A made-up lot in its own in-memory database, together with its true faults."""

    conn: sqlite3.Connection
    lot: str
    truth: list[Fault]


def prepare_lot(seed: int, faults: bool = True) -> PreparedLot:
    measurements, truth = generate_lot(seed, faults)
    conn = connect(":memory:")
    load_measurements(conn, measurements)
    lot = measurements[0].lot
    detect.build_scores(conn, lot)
    return PreparedLot(conn, lot, truth)


def score_kind(kind: str, lot: PreparedLot, settings: Settings) -> Score:
    """Run one detector on one lot and compare it with the truth."""
    reports: Sequence[Any]
    if kind == "drift":
        reports = detect.find_drift(lot.conn, lot.lot, settings)
    else:
        reports = detect.find_clusters(lot.conn, settings)
        if kind == "outlier":
            reports = detect.find_outliers(lot.conn, settings, list(reports))
    return compare(kind, lot.truth, reports)


def tune(seeds: Iterable[int] = TUNING_SEEDS) -> Settings:
    """Choose the settings with the best F1 score on the tuning seeds."""
    lots = [prepare_lot(seed) for seed in seeds]
    best = Settings()
    # Clusters come first, because outliers inside a cluster are not reported.
    for kind, options in TUNING_STEPS:
        results = []
        for option in options:
            total = Score()
            for lot in lots:
                total.add(score_kind(kind, lot, replace(best, **option)))
            results.append((total.f1, option))
        f1, option = max(results, key=lambda result: result[0])
        best = replace(best, **option)
        print(f"{kind}: best F1 {f1:.3f} with {option}")
    return best


TUNING_STEPS: list[tuple[str, list[dict[str, Any]]]] = [
    (
        "cluster",
        [
            {"cluster_score": score, "cluster_neighbours": neighbours, "cluster_dies": dies}
            for score, neighbours, dies in product((1.25, 1.5, 1.75, 2.0), (3, 4), (3, 4, 6))
        ],
    ),
    ("outlier", [{"outlier_score": s} for s in (4.0, 5.0, 5.5, 6.0, 6.5, 7.0, 8.0)]),
    ("drift", [{"drift_t": t} for t in (2.0, 2.5, 3.0, 3.5, 4.0, 5.0)]),
]


def score_lot(job: tuple[int, bool, Settings]) -> dict[str, Score]:
    """Score all detectors on one lot. Runs in a worker process."""
    seed, faults, settings = job
    lot = prepare_lot(seed, faults)
    return {kind: score_kind(kind, lot, settings) for kind in KINDS}


def score_lots(
    seeds: Iterable[int], faults: bool, settings: Settings, workers: int
) -> dict[str, Score]:
    """Add up the scores of many lots. Lots are independent, so they run in parallel."""
    total = {kind: Score() for kind in KINDS}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for scores in pool.map(score_lot, [(seed, faults, settings) for seed in seeds]):
            for kind in KINDS:
                total[kind].add(scores[kind])
    return total


def wilson(hits: int, total: int) -> tuple[float, float]:
    """95% confidence interval for a share. Works better than +/- for small counts."""
    if total == 0:
        return 0.0, 1.0
    z = 1.96
    share = hits / total
    centre = share + z * z / (2 * total)
    margin = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return (centre - margin) / scale, (centre + margin) / scale


def evaluate(
    seeds: Iterable[int] = TEST_SEEDS,
    clean_seeds: Iterable[int] = CLEAN_SEEDS,
    settings: Settings | None = None,
    workers: int = WORKERS,
) -> dict[str, Any]:
    """Score the detectors on unseen lots and return the numbers as plain data."""
    settings = settings or Settings()
    seeds, clean_seeds = list(seeds), list(clean_seeds)
    faulty = score_lots(seeds, True, settings, workers)
    clean = score_lots(clean_seeds, False, settings, workers)
    result: dict[str, Any] = {
        "data": "made-up lots with injected faults",
        "lots": len(seeds),
        "clean_lots": len(clean_seeds),
        "settings": settings.__dict__,
        "kinds": {},
    }
    for kind in KINDS:
        score = faulty[kind]
        groups = {}
        for low, high in SIZE_GROUPS[kind]:
            name = f"{low}-{high}"
            found, missed = score.by_size[name, True], score.by_size[name, False]
            groups[name] = {"found": found, "injected": found + missed}
        result["kinds"][kind] = {
            "found": score.found,
            "missed": score.missed,
            "false": score.false,
            "precision": round(score.precision, 3),
            "precision_95": [round(v, 3) for v in wilson(score.found, score.found + score.false)],
            "recall": round(score.recall, 3),
            "recall_95": [round(v, 3) for v in wilson(score.found, score.found + score.missed)],
            "recall_by_size": groups,
            "false_by_test": dict(score.false_by_test.most_common()),
            "false_alarms_per_clean_lot": round(clean[kind].false / len(clean_seeds), 2),
        }
    return result


def to_markdown(result: dict[str, Any]) -> str:
    """Format the evaluation as tables for people."""

    def pct(value: float) -> str:
        return f"{100 * value:.0f}%"

    lines = [
        "# Fault detection results",
        "",
        f"Made-up data: {result['lots']} lots with injected faults and "
        f"{result['clean_lots']} lots without faults. None were used for tuning.",
        "Created with `chiptest evaluate`. Brackets show the 95% confidence interval.",
        "",
        "| Fault | Injected | Found | False alarms | Precision | Recall "
        "| False alarms per clean lot |",
        "|---|---|---|---|---|---|---|",
    ]
    for kind, r in result["kinds"].items():
        p_low, p_high = r["precision_95"]
        r_low, r_high = r["recall_95"]
        lines.append(
            f"| {kind} | {r['found'] + r['missed']} | {r['found']} | {r['false']} "
            f"| {pct(r['precision'])} ({pct(p_low)} to {pct(p_high)}) "
            f"| {pct(r['recall'])} ({pct(r_low)} to {pct(r_high)}) "
            f"| {r['false_alarms_per_clean_lot']} |"
        )
    lines += [
        "",
        "## Recall by fault size",
        "",
        "Size is in standard deviations of the test.",
        "",
        "| Fault | Size | Found | Injected | Recall |",
        "|---|---|---|---|---|",
    ]
    for kind, r in result["kinds"].items():
        for size, group in r["recall_by_size"].items():
            share = pct(group["found"] / group["injected"]) if group["injected"] else "-"
            lines.append(f"| {kind} | {size} | {group['found']} | {group['injected']} | {share} |")
    lines += ["", "## False alarms by test", "", "| Fault | Test | False alarms |", "|---|---|---|"]
    for kind, r in result["kinds"].items():
        for test, count in r["false_by_test"].items():
            lines.append(f"| {kind} | {test} | {count} |")
    return "\n".join(lines) + "\n"


def save(result: dict[str, Any], folder: str | Path) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "evaluation.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (folder / "evaluation.md").write_text(to_markdown(result), encoding="utf-8")
