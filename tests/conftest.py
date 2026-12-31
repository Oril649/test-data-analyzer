import sqlite3
from collections.abc import Iterator

import pytest

from chiptest.load import Measurement, connect


def make(
    value: float,
    part: str = "D1",
    wafer: str = "W1",
    test: str = "volt",
    x: int | None = 0,
    y: int | None = 0,
    lower: float | None = 0.0,
    upper: float | None = 10.0,
    time: str = "2025-01-01T08:00:00",
) -> Measurement:
    """A measurement with simple defaults, so tests only state what matters."""
    return Measurement("test", "L1", wafer, part, x, y, test, value, "V", lower, upper, time)


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    connection = connect(":memory:")
    yield connection
    connection.close()
