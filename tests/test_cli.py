import json

import pytest

from chiptest.cli import main


@pytest.fixture
def secom_folder(tmp_path):
    """Two made-up lines in the SECOM file format."""
    (tmp_path / "secom.data").write_text("1.5 NaN 3\n2.5 7 3\n")
    (tmp_path / "secom_labels.data").write_text(
        '-1 "19/07/2008 11:55:00"\n1 "20/07/2008 12:00:00"\n'
    )
    return tmp_path


def test_generate_load_report(tmp_path, capsys):
    csv, db = str(tmp_path / "lot.csv"), str(tmp_path / "a.db")
    assert main(["generate", "--seed", "5", "--out", csv]) == 0
    assert json.loads((tmp_path / "lot.truth.json").read_text())["source"] == "made-up"
    assert main(["load", csv, "--db", db]) == 0
    assert main(["report", "--db", db]) == 0
    output = capsys.readouterr().out
    assert "data source: made-up" in output
    assert "Process capability" in output


def test_secom_yield_uses_the_label(secom_folder, tmp_path, capsys):
    db = str(tmp_path / "a.db")
    assert main(["secom", str(secom_folder), "--features", "2", "--db", db]) == 0
    assert main(["report", "--db", db, "--lot", "SECOM"]) == 0
    output = capsys.readouterr().out
    assert "Yield 50.00%   1 of 2" in output
    assert "CC BY 4.0" in output


def test_errors_are_short_messages(tmp_path, capsys):
    assert main(["report", "--db", str(tmp_path / "missing.db")]) == 2
    assert main(["load", str(tmp_path / "missing.csv"), "--db", str(tmp_path / "a.db")]) == 2
    assert capsys.readouterr().err.count("Error:") == 2
