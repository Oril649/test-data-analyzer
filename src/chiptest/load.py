"""Read test measurements from CSV, check them and store them in SQLite."""

import csv
import math
import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


@dataclass(frozen=True)
class Measurement:
    """One row of the CSV file."""

    source: str
    lot: str
    wafer: str
    part: str
    x: int | None
    y: int | None
    test: str
    value: float
    unit: str
    lower_limit: float | None
    upper_limit: float | None
    tested_at: str


COLUMNS = [f.name for f in fields(Measurement)]


@dataclass
class LoadReport:
    """What happened during an import."""

    loaded: int = 0
    errors: list[str] = field(default_factory=list)


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a database and create the tables if they do not exist yet."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def _number(text: str, column: str) -> float:
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{column} is not a number: {text!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"{column} is not a finite number: {text!r}")
    return number


def parse_row(row: dict[str, str | None]) -> Measurement:
    """Turn one CSV row into a Measurement, or raise ValueError with the reason."""
    text = {name: (row.get(name) or "").strip() for name in COLUMNS}
    for name in ("source", "lot", "wafer", "part", "test", "value", "tested_at"):
        if not text[name]:
            raise ValueError(f"{name} is empty")
    lower = _number(text["lower_limit"], "lower_limit") if text["lower_limit"] else None
    upper = _number(text["upper_limit"], "upper_limit") if text["upper_limit"] else None
    if lower is not None and upper is not None and lower >= upper:
        raise ValueError("lower_limit must be below upper_limit")
    return Measurement(
        source=text["source"],
        lot=text["lot"],
        wafer=text["wafer"],
        part=text["part"],
        x=int(text["x"]) if text["x"] else None,
        y=int(text["y"]) if text["y"] else None,
        test=text["test"],
        value=_number(text["value"], "value"),
        unit=text["unit"],
        lower_limit=lower,
        upper_limit=upper,
        tested_at=datetime.fromisoformat(text["tested_at"]).isoformat(),
    )


class Loader:
    """Writes measurements and remembers the ids of rows it has already created."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.wafers: dict[tuple[str, str], int] = {}
        self.tests: dict[str, tuple[int, float | None, float | None]] = {}
        self.dies: dict[tuple[int, str], int] = {}

    def add(self, m: Measurement) -> None:
        # Check the test limits first, so a rejected row leaves nothing behind.
        test_id = self._test_id(m)
        die_id = self._die_id(m, self._wafer_id(m))
        # A repeated test replaces the old value only if it is not older.
        # This also makes it safe to load the same file twice.
        self.conn.execute(
            """
            INSERT INTO measurements (die_id, test_id, value, tested_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (die_id, test_id) DO UPDATE
                SET value = excluded.value, tested_at = excluded.tested_at
                WHERE excluded.tested_at >= measurements.tested_at
            """,
            (die_id, test_id, m.value, m.tested_at),
        )

    def _test_id(self, m: Measurement) -> int:
        if m.test not in self.tests:
            self.conn.execute(
                "INSERT OR IGNORE INTO tests (name, unit, lower_limit, upper_limit)"
                " VALUES (?, ?, ?, ?)",
                (m.test, m.unit, m.lower_limit, m.upper_limit),
            )
            row = self.conn.execute(
                "SELECT test_id, lower_limit, upper_limit FROM tests WHERE name = ?", (m.test,)
            ).fetchone()
            self.tests[m.test] = (row["test_id"], row["lower_limit"], row["upper_limit"])
        test_id, lower, upper = self.tests[m.test]
        if (lower, upper) != (m.lower_limit, m.upper_limit):
            raise ValueError(f"limits of {m.test} differ from the limits already stored")
        return test_id

    def _wafer_id(self, m: Measurement) -> int:
        key = (m.lot, m.wafer)
        if key not in self.wafers:
            self.conn.execute(
                "INSERT OR IGNORE INTO wafers (lot, name, source) VALUES (?, ?, ?)",
                (m.lot, m.wafer, m.source),
            )
            row = self.conn.execute(
                "SELECT wafer_id FROM wafers WHERE lot = ? AND name = ?", key
            ).fetchone()
            self.wafers[key] = row["wafer_id"]
        return self.wafers[key]

    def _die_id(self, m: Measurement, wafer_id: int) -> int:
        key = (wafer_id, m.part)
        if key not in self.dies:
            self.conn.execute(
                "INSERT OR IGNORE INTO dies (wafer_id, part, x, y) VALUES (?, ?, ?, ?)",
                (wafer_id, m.part, m.x, m.y),
            )
            row = self.conn.execute(
                "SELECT die_id FROM dies WHERE wafer_id = ? AND part = ?", key
            ).fetchone()
            self.dies[key] = row["die_id"]
        return self.dies[key]


def load_measurements(conn: sqlite3.Connection, measurements: Iterable[Measurement]) -> None:
    """Store measurements that are already checked, in one transaction."""
    loader = Loader(conn)
    with conn:
        for measurement in measurements:
            loader.add(measurement)


def load_csv(conn: sqlite3.Connection, path: str | Path) -> LoadReport:
    """Load a CSV file. Bad rows are skipped and listed with their line number."""
    report = LoadReport()
    loader = Loader(conn)
    with conn, open(path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        missing = [name for name in COLUMNS if name not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"missing columns: {', '.join(missing)}")
        for row in reader:
            try:
                loader.add(parse_row(row))
                report.loaded += 1
            except ValueError as error:
                report.errors.append(f"line {reader.line_num}: {error}")
    return report


def write_csv(path: str | Path, measurements: Iterable[Measurement]) -> int:
    """Write measurements to a CSV file and return the number of rows."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for count, row in enumerate(_as_rows(measurements), start=1):  # noqa: B007
            writer.writerow(row)
    return count


def _as_rows(measurements: Iterable[Measurement]) -> Iterator[list[object]]:
    for m in measurements:
        yield [getattr(m, name) for name in COLUMNS]
