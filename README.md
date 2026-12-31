# Chip test analyzer

A small Python tool that finds problems in semiconductor test data. It loads measurements from CSV into SQLite, then reports yield, failing tests, outliers, clusters on the wafer, drift over time and process capability (Cpk).

> **The wafer data is made up.** A program in this repository creates it, with faults added on purpose. It does not come from a company. Every row, report and page is labelled `made-up`.

![Dashboard with a wafer map, yield per wafer, trend, failures and Cpk](docs/dashboard.png)

*Made-up data. The dots on the wafer map mark a cluster that the tool found: neighbouring dies with low resistance.*

## Quick start

You need Python 3.10 or newer and `make` (macOS or Linux).

```bash
make run
```

This creates a virtual environment, installs the tool, creates one made-up lot, loads it and opens the dashboard at <http://localhost:8501>. Stop it with Ctrl+C. The environment needs about 400 MB.

Run all checks (lint, format, types and tests):

```bash
make test
```

<details>
<summary>Without make, for example on Windows</summary>

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dashboard,dev]"
chiptest generate
chiptest load data/made_up_lot.csv
chiptest dashboard
```

I have not tested this on Windows.

</details>

## Command line

```
chiptest generate --seed 7 --out data/lot7.csv   create a made-up lot and a list of its true faults
chiptest load data/lot7.csv                      check a CSV file and load it into SQLite
chiptest report --lot MADEUP-0007                print yield, failures, Cpk and faults
chiptest dashboard                               open the dashboard
chiptest evaluate                                measure the fault detection
```

The core has no dependencies outside the Python standard library. Only the dashboard needs Streamlit.

## Design

```mermaid
flowchart LR
    G[generate.py<br>made-up lot] --> C[CSV]
    S[secom.py<br>real data] --> L
    C --> L[load.py<br>check rows]
    L --> D[(SQLite)]
    D --> A[analysis.py<br>yield, Cpk]
    D --> F[detect.py<br>faults]
    A --> R[Report and dashboard]
    F --> R
    G -. true faults .-> E[evaluate.py]
    F --> E
```

- **SQL does the work.** Pass/fail rules, quartiles (window functions) and neighbour counts (a self-join) are SQL queries. pandas is used only to pass small results to the charts.
- **Safe import.** Bad rows are skipped and listed with their line number. A repeated test replaces the older value, so loading a file twice changes nothing.
- **Outliers:** a die far from the median of its own wafer, measured with quartiles.
- **Clusters:** at least four neighbouring dies that are all unusually high or all unusually low.
- **Drift:** a straight line through the wafer means, with a slope that is large compared with the noise.
- **Cpk and Ppk:** Cpk uses the spread inside wafers, Ppk the spread of the whole lot.

## Measured results

The detection settings were chosen on 20 lots (seeds 0-19). They were then measured once on 60 other lots with faults and 20 lots without faults. Brackets show the 95% confidence interval.

| Fault | Injected | Precision | Recall | False alarms per clean lot |
|---|---|---|---|---|
| Outlier | 938 | 77% (74 to 80) | 64% (61 to 67) | 3.45 |
| Cluster | 232 | 91% (85 to 94) | 63% (57 to 69) | 0.15 |
| Drift | 58 | 96% (88 to 99) | 95% (86 to 98) | 0.05 |

Precision is the share of reports that are real faults. Recall is the share of real faults that were found.

**Where it is weak**

- **Skewed values.** All 184 false outliers come from one test, `gate_leakage`. Its values have a long tail to the right, and the detector expects a symmetric shape.
- **Small outliers.** Only 17% of outliers of 4 to 5 standard deviations are found, against 91% of those of 8 to 10. The skewed test forces a high limit for all tests.
- **Weak clusters.** Only 18% of clusters shifted by 1.5 to 2 standard deviations are found, against 89% at 3 to 4.

All numbers, also by fault size, are in [results/evaluation.md](results/evaluation.md). `make evaluate` creates them again (a few minutes).

### Check with real data

`make secom` downloads and loads [SECOM](https://doi.org/10.24432/C54305), a public dataset from a real chip factory. The tool counts 104 failures in 1,567 units (93.4% yield), the same number as in the dataset's own description.

SECOM has no die positions or limits, so there is no wafer map and no Cpk. It has no list of true faults either, so the outliers and drift that the tool reports there cannot be checked. Days are used in place of wafers, and some days have only a few units, which makes the outlier scores unreliable.

## Limits

- The results describe made-up data. I wrote both the generator and the detectors, so real data would probably be harder.
- Cpk assumes a bell-shaped distribution, so it is misleading for `gate_leakage`.
- Drift detection looks for a steady change. A sudden jump may also be reported as drift.
- Two separate clusters for the same test on one wafer are reported as one.
- A test has one pair of limits. Rows with different limits are rejected.
- The GitHub Actions workflow is included but has not run on GitHub yet.

## Project layout

```
src/chiptest/   the package: load, analysis, detect, evaluate, generate, secom, cli, dashboard
tests/          pytest tests
results/        measured detection results
EXPLAIN.md      how each part works and why
```

## Licence and credits

The code uses the [MIT licence](LICENSE). SECOM is not included here. It is by M. McCann and A. Johnston (2008), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The first version was built with the help of Claude Code.
