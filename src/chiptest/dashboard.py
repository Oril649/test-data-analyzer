"""Streamlit dashboard. Start it with `chiptest dashboard`.

The page only shows data. All numbers come from analysis.py and detect.py.
"""

import sqlite3
import sys
from pathlib import Path
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from chiptest import analysis, detect
from chiptest.load import connect

BLUE, RED, GRAY, INK = "#257de0", "#dc3c3d", "#c9ced6", "#666666"


def table(rows: list[sqlite3.Row]) -> pd.DataFrame:
    return pd.DataFrame([dict(row) for row in rows])


@st.cache_data(show_spinner="Analyzing the lot ...")
def analyze(db: str, changed: float, lot: str) -> dict[str, Any]:
    """All results for one lot. `changed` is the file time, so new data clears the cache."""
    conn = connect(db)
    result = {
        "total": dict(analysis.lot_yield(conn, lot)),
        "wafers": table(analysis.wafer_yield(conn, lot)),
        "failing": table(analysis.failing_tests(conn, lot)),
        "means": table(analysis.wafer_means(conn, lot)),
        "capability": pd.DataFrame(analysis.capability(conn, lot)),
        "found": detect.detect(conn, lot),
    }
    conn.close()
    return result


@st.cache_data
def die_map(db: str, changed: float, lot: str, wafer: str, test: str) -> pd.DataFrame:
    conn = connect(db)
    rows = table(analysis.wafer_map(conn, lot, wafer, test))
    conn.close()
    return rows


def wafer_chart(
    dies: pd.DataFrame, found: detect.Findings, wafer: str, test: str, by_value: bool
) -> alt.LayerChart:
    """Draw one square per die, and mark the dies the detectors reported."""
    cluster = {p for c in found.clusters if (c.wafer, c.test) == (wafer, test) for p in c.parts}
    outlier = {o.part for o in found.outliers if (o.wafer, o.test) == (wafer, test)}
    dies = dies.assign(
        result=dies["die_failed"].map({0: "Pass", 1: "Fail"}),
        detected=[
            "Cluster" if p in cluster else "Outlier" if p in outlier else "" for p in dies["part"]
        ],
    )
    color: Any
    if by_value:
        median = float(dies["value"].median())
        spread = float((dies["value"] - median).abs().quantile(0.98)) or 1.0
        color = alt.Color(
            "value:Q",
            title=dies["unit"].iloc[0],
            scale=alt.Scale(
                domain=[median - spread, median, median + spread],
                range=[BLUE, "#efefef", RED],
                clamp=True,
            ),
        )
    else:
        scale = alt.Scale(domain=["Pass", "Fail"], range=[GRAY, RED])
        color = alt.Color("result:N", title="Die result", scale=scale)
    base = alt.Chart(dies).encode(
        x=alt.X("x:O", axis=None),
        y=alt.Y("y:O", axis=None, sort="descending"),
        tooltip=["part", "x", "y", alt.Tooltip("value:Q", title=test), "result", "detected"],
    )
    squares = base.mark_rect(stroke="white", strokeWidth=2, cornerRadius=3).encode(color=color)
    marks = (
        base.transform_filter("datum.detected != ''")
        .mark_point(size=70, filled=True, color="#191919", opacity=1)
        .encode(
            shape=alt.Shape(
                "detected:N",
                title="Detected",
                scale=alt.Scale(domain=["Cluster", "Outlier"], range=["circle", "triangle-up"]),
            )
        )
    )
    return alt.layer(squares, marks).resolve_scale(color="independent").properties(height=400)


def yield_chart(wafers: pd.DataFrame, selected: str) -> alt.Chart:
    """Yield per wafer. The axis does not start at zero, so points are used, not bars."""
    chart: alt.Chart = (
        alt.Chart(wafers)
        .mark_point(filled=True, size=80, opacity=1)
        .encode(
            x=alt.X("wafer:O", title="Wafer, in test order", sort=None),
            y=alt.Y("yield_pct:Q", title="Yield (%)", scale=alt.Scale(zero=False, nice=True)),
            color=alt.condition(alt.datum.wafer == selected, alt.value(BLUE), alt.value(GRAY)),
            tooltip=["wafer", "dies", "passed", alt.Tooltip("yield_pct:Q", format=".1f")],
        )
        .properties(height=190)
    )
    return chart


def trend_chart(means: pd.DataFrame, unit: str) -> alt.Chart:
    chart: alt.Chart = (
        alt.Chart(means)
        .mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(color=BLUE, size=60))
        .encode(
            x=alt.X("wafer:O", title="Wafer, in test order", sort=None),
            y=alt.Y("mean:Q", title=f"Wafer mean ({unit})", scale=alt.Scale(zero=False)),
            tooltip=["wafer", alt.Tooltip("mean:Q", format=".4g"), "tested_at"],
        )
        .properties(height=230)
    )
    return chart


def failure_chart(failing: pd.DataFrame) -> alt.LayerChart:
    base = alt.Chart(failing).encode(
        x=alt.X("failures:Q", title="Dies that failed this test"),
        y=alt.Y("test:N", title=None, sort="-x", axis=alt.Axis(labelLimit=200)),
        tooltip=["test", "measured", "failures", "only_failure"],
    )
    bars = base.mark_bar(color=BLUE, size=16, cornerRadiusEnd=4)
    return alt.layer(
        bars, base.mark_text(align="left", dx=5, color=INK).encode(text="failures:Q")
    ).properties(height=230)


def show_lot(db: str, changed: float, lot: str) -> None:
    data = analyze(db, changed, lot)
    found: detect.Findings = data["found"]

    # Start on the strongest cluster, because it is the most interesting wafer.
    strongest = max(found.clusters, key=lambda c: abs(c.mean_score), default=None)
    wafers = list(data["wafers"]["wafer"])
    tests = sorted(data["means"]["test"].unique())
    left, middle, right = st.columns(3)
    wafer = left.selectbox("Wafer", wafers, wafers.index(strongest.wafer) if strongest else 0)
    test = middle.selectbox("Test", tests, tests.index(strongest.test) if strongest else 0)
    view = right.radio("Wafer map shows", ["Test value", "Pass / fail"], horizontal=True)

    total = data["total"]
    tiles = st.columns(5)
    tiles[0].metric("Yield", f"{total['yield_pct']:.1f}%")
    tiles[1].metric("Dies tested", f"{total['dies']:,}")
    tiles[2].metric("Clusters found", len(found.clusters))
    tiles[3].metric("Outliers found", len(found.outliers))
    tiles[4].metric("Drifting tests", len(found.drifts))

    left, right = st.columns([2, 3])
    with left:
        st.subheader(f"Wafer map: {wafer}")
        dies = die_map(db, changed, lot, wafer, test)
        if dies.empty:
            st.info("This data has no die positions, so there is no wafer map.")
        else:
            by_value = view == "Test value"
            st.altair_chart(wafer_chart(dies, found, wafer, test, by_value), width="stretch")
    with right:
        st.subheader("Yield per wafer")
        st.altair_chart(yield_chart(data["wafers"], wafer), width="stretch")
        drift = next((d for d in found.drifts if d.test == test), None)
        st.subheader(f"Trend: {test}")
        means = data["means"][data["means"]["test"] == test]
        st.altair_chart(trend_chart(means, means["unit"].iloc[0]), width="stretch")
        if drift:
            st.warning(f"Drift found: about {drift.total_change:+.3g} over the lot.", icon="⚠️")
        else:
            st.caption("No drift found for this test.")

    left, right = st.columns(2)
    with left:
        st.subheader("Failures by test")
        failing = data["failing"]
        failing = failing[failing["failures"] > 0]
        if failing.empty:
            st.success("No failures in this lot.")
        else:
            st.altair_chart(failure_chart(failing), width="stretch")
    with right:
        st.subheader("Process capability")
        capability = data["capability"]
        if not capability.empty:
            capability = capability.dropna(subset=["cpk"])
        if capability.empty:
            st.info("No Cpk, because this data has no limits.")
        else:
            columns = ["test", "unit", "mean", "lower", "upper", "cpk", "ppk"]
            st.dataframe(capability[columns].round(3), hide_index=True, width="stretch")
            st.caption(
                "Cpk uses the spread inside wafers, Ppk the spread of the whole lot. "
                "1.33 is a common target. Both assume a bell-shaped distribution."
            )

    st.subheader("Detected faults")
    tabs = st.tabs(["Clusters", "Outliers", "Drift"])
    for tab, rows in zip(tabs, (found.clusters, found.outliers, found.drifts), strict=True):
        frame = pd.DataFrame(rows)
        if frame.empty:
            tab.write("None found.")
        else:
            tab.dataframe(frame, hide_index=True, width="stretch")


def main() -> None:
    st.set_page_config(page_title="Chip test analyzer", layout="wide")
    st.title("Chip test analyzer")
    db = sys.argv[1] if len(sys.argv) > 1 else "data/chiptest.db"
    if not Path(db).exists():
        st.error(f"{db} does not exist. Load data first, for example with `make data`.")
        return
    conn = connect(db)
    lots = {row["lot"]: row["source"] for row in analysis.lots(conn)}
    conn.close()
    if not lots:
        st.error("The database is empty.")
        return
    lot = st.selectbox("Lot", list(lots))
    if lots[lot] == "made-up":
        st.info("MADE-UP DATA: created by a program, with faults added on purpose.", icon="🧪")
    else:
        st.info(f"Data source: {lots[lot]}")
    show_lot(db, Path(db).stat().st_mtime, lot)


if __name__ == "__main__":
    main()
