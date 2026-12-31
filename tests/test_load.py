import pytest

from chiptest import load
from chiptest.load import COLUMNS, load_csv, load_measurements, write_csv
from conftest import make


def values(conn):
    return [row["value"] for row in conn.execute("SELECT value FROM results ORDER BY part, test")]


def write_lines(path, *lines):
    path.write_text("\n".join([",".join(COLUMNS), *lines]) + "\n", encoding="utf-8")
    return path


def test_csv_round_trip_keeps_every_field(conn, tmp_path):
    original = [make(1.25, "D1"), make(2.5, "D2", test="amp", x=None, y=None, lower=None)]
    write_csv(tmp_path / "a.csv", original)
    report = load_csv(conn, tmp_path / "a.csv")
    assert (report.loaded, report.errors) == (2, [])
    rows = conn.execute("SELECT * FROM results ORDER BY part").fetchall()
    assert [r["value"] for r in rows] == [1.25, 2.5]
    assert (rows[0]["x"], rows[1]["x"]) == (0, None)
    assert (rows[0]["lower_limit"], rows[1]["lower_limit"]) == (0.0, None)


def test_loading_the_same_file_twice_does_not_duplicate(conn, tmp_path):
    write_csv(tmp_path / "a.csv", [make(1, "D1"), make(2, "D2")])
    load_csv(conn, tmp_path / "a.csv")
    load_csv(conn, tmp_path / "a.csv")
    assert values(conn) == [1, 2]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_the_newest_retest_wins_in_any_order(conn, order):
    pair = [make(1, time="2025-01-01T08:00:00"), make(2, time="2025-01-01T09:00:00")]
    load_measurements(conn, [pair[i] for i in order])
    assert values(conn) == [2]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("s,L,W,D9,0,0,volt,abc,V,0,10,2025-01-01", "value is not a number"),
        ("s,L,W,D9,0,0,volt,nan,V,0,10,2025-01-01", "not a finite number"),
        ("s,L,W,D9,0,0,volt,,V,0,10,2025-01-01", "value is empty"),
        ("s,L,W,D9,0,0,volt,1,V,10,0,2025-01-01", "lower_limit must be below"),
        ("s,L,W,D9,0,0,volt,1,V,0,99,2025-01-01", "limits of volt differ"),
        ("s,L,W,D9,0,0,volt,1,V,0,10,yesterday", "yesterday"),
        ("s,L,W,D9,left,0,volt,1,V,0,10,2025-01-01", "left"),
        ("s,L,W", "part is empty"),
    ],
)
def test_bad_rows_are_skipped_and_explained(conn, tmp_path, line, reason):
    good = "s,L,W,D1,0,0,volt,5,V,0,10,2025-01-01"
    report = load_csv(conn, write_lines(tmp_path / "a.csv", good, line))
    assert report.loaded == 1
    assert len(report.errors) == 1
    assert report.errors[0].startswith("line 3:")
    assert reason in report.errors[0]
    assert conn.execute("SELECT COUNT(*) FROM dies").fetchone()[0] == 1


def test_missing_column_is_an_error(conn, tmp_path):
    (tmp_path / "a.csv").write_text("lot,wafer\nL,W\n")
    with pytest.raises(ValueError, match="missing columns: source"):
        load_csv(conn, tmp_path / "a.csv")


def test_database_file_can_be_opened_again(tmp_path):
    path = tmp_path / "new_folder" / "a.db"
    first = load.connect(path)
    load_measurements(first, [make(1)])
    first.close()
    assert values(load.connect(path)) == [1]
