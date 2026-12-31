"""Create MADE-UP test data with known faults, so detection can be measured.

Every value starts as a "z score": how many standard deviations it is away from
the normal mean. Faults are added to the z score. At the end the z score is
converted to a real unit such as volts.
"""

import json
import math
import random
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from chiptest.load import Measurement

SOURCE = "made-up"
WAFERS = 25
RADIUS = 7  # wafer radius, counted in dies
WAFER_NOISE = 0.25  # normal wafer-to-wafer change, in z units
MAX_EDGE_EFFECT = 0.5  # normal difference between wafer centre and edge


@dataclass(frozen=True)
class TestSpec:
    """A made-up electrical test. The numbers are plausible, not from a real product."""

    __test__ = False  # tells pytest that this is not a test class

    name: str
    unit: str
    mean: float
    sd: float
    lower: float | None
    upper: float | None
    skewed: bool = False  # True: values have a long tail to the right

    def value(self, z: float) -> float:
        if self.skewed:
            return self.mean * math.exp(self.sd * z)
        return self.mean + self.sd * z


SPECS = [
    TestSpec("threshold_voltage", "V", 3.0, 0.08, 2.7, 3.3),
    TestSpec("on_resistance", "mOhm", 45.0, 1.5, 40.0, 50.0),
    TestSpec("breakdown_voltage", "V", 690.0, 9.0, 660.0, None),
    TestSpec("gate_leakage", "nA", 10.0, 0.35, None, 32.0, skewed=True),
    TestSpec("supply_current", "mA", 2.5, 0.07, 2.27, 2.73),
    TestSpec("switching_time", "ns", 32.0, 1.1, 28.2, 35.8),
]


@dataclass(frozen=True)
class Fault:
    """One injected fault: the ground truth. `size` is in z units."""

    kind: str  # "outlier", "cluster" or "drift"
    test: str
    size: float
    wafer: str | None = None  # None for drift, which affects the whole lot
    parts: list[str] = field(default_factory=list)


def wafer_positions() -> list[tuple[int, int]]:
    """All die positions inside a round wafer."""
    span = range(-RADIUS, RADIUS + 1)
    return [(x, y) for y in span for x in span if x * x + y * y <= (RADIUS + 0.3) ** 2]


def _signed(rng: random.Random, low: float, high: float) -> float:
    return rng.choice([-1, 1]) * rng.uniform(low, high)


def generate_lot(seed: int, faults: bool = True) -> tuple[list[Measurement], list[Fault]]:
    """Create one lot. The same seed always gives the same data."""
    rng = random.Random(seed)
    lot = f"MADEUP-{seed:04d}"
    positions = wafer_positions()
    parts = {position: f"D{i:03d}" for i, position in enumerate(positions, start=1)}
    wafers = [f"W{i:02d}" for i in range(1, WAFERS + 1)]
    truth: list[Fault] = []
    # shift[(wafer, test, position)] is the extra z score caused by a fault.
    shift: dict[tuple[str, str, tuple[int, int]], float] = {}
    drift: dict[tuple[str, str], float] = {}

    if faults:
        for spec in rng.sample(SPECS, rng.randint(0, 2)):
            size = _signed(rng, 0.3, 3.0)
            start = rng.randint(0, 10)
            for i in range(start, WAFERS):
                drift[wafers[i], spec.name] = size * (i - start) / (WAFERS - 1 - start)
            truth.append(Fault("drift", spec.name, size))

        places = [(wafer, spec.name) for wafer in wafers for spec in SPECS]
        for wafer, test in rng.sample(places, rng.randint(2, 6)):
            size = _signed(rng, 1.5, 4.0)
            cx, cy = rng.choice(positions)
            radius = rng.uniform(1.5, 3.0)
            region = [p for p in positions if math.dist(p, (cx, cy)) <= radius]
            for position in region:
                shift[wafer, test, position] = size
            truth.append(Fault("cluster", test, size, wafer, [parts[p] for p in region]))

        for _ in range(rng.randint(10, 20)):
            wafer, test = rng.choice(places)
            position = rng.choice(positions)
            if (wafer, test, position) in shift:
                continue  # keep outliers and clusters apart, so the truth is clear
            size = _signed(rng, 4.0, 10.0)
            shift[wafer, test, position] = size
            truth.append(Fault("outlier", test, size, wafer, [parts[position]]))

    edge_effect = {spec.name: rng.uniform(-MAX_EDGE_EFFECT, MAX_EDGE_EFFECT) for spec in SPECS}
    start_time = datetime(2025, 1, 6, 8, 0)
    measurements: list[Measurement] = []
    for i, wafer in enumerate(wafers):
        base = {
            spec.name: rng.gauss(0, WAFER_NOISE) + drift.get((wafer, spec.name), 0.0)
            for spec in SPECS
        }
        for j, position in enumerate(positions):
            x, y = position
            from_centre = (x * x + y * y) / RADIUS**2
            tested_at = (start_time + timedelta(minutes=40 * i, seconds=6 * j)).isoformat()
            for spec in SPECS:
                z = (
                    rng.gauss(0, 1)
                    + base[spec.name]
                    + edge_effect[spec.name] * from_centre
                    + shift.get((wafer, spec.name, position), 0.0)
                )
                measurements.append(
                    Measurement(
                        SOURCE, lot, wafer, parts[position], x, y,
                        spec.name, round(spec.value(z), 5), spec.unit,
                        spec.lower, spec.upper, tested_at,
                    )
                )  # fmt: skip
    return measurements, truth


def write_truth(path: str | Path, truth: list[Fault]) -> None:
    """Save the injected faults next to the data. The detectors never read this file."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    content = {"source": SOURCE, "faults": [asdict(fault) for fault in truth]}
    Path(path).write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8")
