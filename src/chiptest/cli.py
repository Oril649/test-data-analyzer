"""Command line tool. Run `chiptest --help` for the list of commands."""

import argparse
import sqlite3
import subprocess
import sys
from pathlib import Path

from chiptest import analysis, detect, evaluate, generate, load, secom

DEFAULT_DB = "data/chiptest.db"


def cmd_generate(args: argparse.Namespace) -> int:
    measurements, truth = generate.generate_lot(args.seed)
    rows = load.write_csv(args.out, measurements)
    truth_path = Path(args.out).with_suffix(".truth.json")
    generate.write_truth(truth_path, truth)
    print(f"Wrote {rows} MADE-UP measurements to {args.out}")
    print(f"Wrote {len(truth)} injected faults to {truth_path}")
    return 0


def cmd_load(args: argparse.Namespace) -> int:
    report = load.load_csv(load.connect(args.db), args.csv)
    print(f"Loaded {report.loaded} rows into {args.db}, skipped {len(report.errors)}")
    for error in report.errors[:10]:
        print(f"  {error}")
    if len(report.errors) > 10:
        print(f"  ... and {len(report.errors) - 10} more")
    return 1 if report.errors else 0


def cmd_secom(args: argparse.Namespace) -> int:
    load.load_measurements(load.connect(args.db), secom.read_secom(args.folder, args.features))
    print(f"Loaded SECOM with {args.features} sensors into {args.db}")
    return 0


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def print_report(conn: sqlite3.Connection, lot: str, source: str) -> None:
    total = analysis.lot_yield(conn, lot)
    print(f"\nLot {lot}   (data source: {source})")
    print(f"Yield {total['yield_pct']:.2f}%   {total['passed']} of {total['dies']} dies passed")

    print("\nFailing tests          failures  only failure")
    for row in analysis.failing_tests(conn, lot):
        if row["failures"]:
            print(f"  {row['test']:<20} {row['failures']:>8} {row['only_failure']:>13}")

    limited = [c for c in analysis.capability(conn, lot) if c.cpk is not None]
    if limited:
        print("\nProcess capability          Cpk     Ppk")
        for c in limited:
            print(f"  {c.test:<20} {_number(c.cpk):>8} {_number(c.ppk):>7}")

    found = detect.detect(conn, lot)
    print(f"\nDrift ({len(found.drifts)})")
    for d in found.drifts:
        print(f"  {d.test:<20} changed by {d.total_change:+.3g} over the lot (t = {d.t:.1f})")
    print(f"\nClusters ({len(found.clusters)})")
    for k in found.clusters[:15]:
        print(f"  {k.wafer} {k.test:<20} {len(k.parts)} dies, mean score {k.mean_score:+.1f}")
    print(f"\nOutliers ({len(found.outliers)}, strongest 10 shown)")
    for o in found.outliers[:10]:
        print(f"  {o.wafer} {o.part} {o.test:<20} value {o.value:g}, score {o.score:+.1f}")


def cmd_report(args: argparse.Namespace) -> int:
    if not Path(args.db).exists():
        raise ValueError(f"{args.db} does not exist. Load a CSV file first.")
    conn = load.connect(args.db)
    all_lots = analysis.lots(conn)
    chosen = [row for row in all_lots if args.lot in (None, row["lot"])]
    if not chosen:
        raise ValueError(f"no such lot. Available: {[row['lot'] for row in all_lots]}")
    for row in chosen:
        print_report(conn, row["lot"], row["source"])
    return 0


def cmd_tune(args: argparse.Namespace) -> int:
    print(evaluate.tune())
    print("Put these values into the Settings class in detect.py.")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    result = evaluate.evaluate(workers=args.workers)
    evaluate.save(result, args.out)
    print(evaluate.to_markdown(result))
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    page = Path(__file__).with_name("dashboard.py")
    command = [sys.executable, "-m", "streamlit", "run", str(page)]
    options = [
        "--server.address=localhost",
        "--server.showEmailPrompt=false",
        "--browser.gatherUsageStats=false",
        "--theme.base=light",
    ]
    return subprocess.call([*command, *options, "--", args.db])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chiptest", description="Analyze chip test data.")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("generate", help="create a made-up lot with known faults")
    p.add_argument("--seed", type=int, default=2025)
    p.add_argument("--out", default="data/made_up_lot.csv")
    p.set_defaults(run=cmd_generate)

    p = commands.add_parser("load", help="load a CSV file into the database")
    p.add_argument("csv")
    p.set_defaults(run=cmd_load)

    p = commands.add_parser("secom", help="load the real SECOM dataset from a folder")
    p.add_argument("folder")
    p.add_argument("--features", type=int, default=50, help="number of sensors to load")
    p.set_defaults(run=cmd_secom)

    p = commands.add_parser("report", help="print yield, failures, Cpk and faults")
    p.add_argument("--lot", help="only this lot (default: all lots)")
    p.set_defaults(run=cmd_report)

    p = commands.add_parser("dashboard", help="open the dashboard in the browser")
    p.set_defaults(run=cmd_dashboard)

    for name in ("load", "secom", "report", "dashboard"):
        commands.choices[name].add_argument("--db", default=DEFAULT_DB)

    p = commands.add_parser("tune", help="choose detection settings on the tuning seeds")
    p.set_defaults(run=cmd_tune)

    p = commands.add_parser("evaluate", help="measure precision and recall on unseen seeds")
    p.add_argument("--out", default="results")
    p.add_argument("--workers", type=int, default=evaluate.WORKERS)
    p.set_defaults(run=cmd_evaluate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        code: int = args.run(args)
        return code
    except (ValueError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
