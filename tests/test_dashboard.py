import sys
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

import chiptest
from chiptest.generate import generate_lot
from chiptest.load import connect, load_measurements

PAGE = Path(chiptest.__file__).with_name("dashboard.py")


def open_page(monkeypatch, db):
    monkeypatch.setattr(sys, "argv", ["dashboard.py", str(db)])
    return AppTest.from_file(str(PAGE), default_timeout=120).run()


def test_page_shows_made_up_label_and_results(monkeypatch, tmp_path):
    conn = connect(tmp_path / "a.db")
    load_measurements(conn, generate_lot(5)[0])
    conn.close()
    page = open_page(monkeypatch, tmp_path / "a.db")
    assert not page.exception
    assert "MADE-UP DATA" in page.info[0].value
    assert page.metric[0].label == "Yield"
    page.radio[0].set_value("Pass / fail").run()
    assert not page.exception


def test_page_works_without_positions_and_limits(monkeypatch, tmp_path):
    from chiptest.secom import read_secom

    lines = range(1, 10)
    (tmp_path / "secom.data").write_text("".join(f"{i} {i * i}\n" for i in lines))
    (tmp_path / "secom_labels.data").write_text(
        "".join(f'-1 "{i:02d}/07/2008 1{i % 2}:00:00"\n' for i in lines)
    )
    conn = connect(tmp_path / "a.db")
    load_measurements(conn, read_secom(tmp_path))
    conn.close()
    page = open_page(monkeypatch, tmp_path / "a.db")
    assert not page.exception
    assert any("no die positions" in info.value for info in page.info)


def test_missing_database_shows_a_hint(monkeypatch, tmp_path):
    page = open_page(monkeypatch, tmp_path / "missing.db")
    assert "does not exist" in page.error[0].value
