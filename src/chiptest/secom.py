"""Convert the public SECOM dataset (real factory data) to our CSV format.

SECOM: M. McCann and A. Johnston, 2008, UCI Machine Learning Repository,
https://doi.org/10.24432/C54305, licence CC BY 4.0.

SECOM has no wafer numbers, die positions, test names or limits. So:
  * each calendar day becomes one "wafer" group (it is NOT a real wafer),
  * positions and limits stay empty, so there is no wafer map and no Cpk,
  * the pass/fail label becomes a test called final_result (0 = pass, 1 = fail).
"""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from chiptest.load import Measurement

SOURCE = "SECOM (UCI, CC BY 4.0)"
LOT = "SECOM"


def read_secom(folder: str | Path, features: int = 50) -> Iterator[Measurement]:
    """Yield measurements for the first `features` sensor columns."""
    folder = Path(folder)
    with (
        open(folder / "secom.data", encoding="utf-8") as data,
        open(folder / "secom_labels.data", encoding="utf-8") as labels,
    ):
        for number, (values, label) in enumerate(zip(data, labels, strict=True), start=1):
            result, time_text = label.strip().split(" ", 1)
            time = datetime.strptime(time_text.strip('"'), "%d/%m/%Y %H:%M:%S")
            row = {"final_result": 1.0 if result == "1" else 0.0}
            for i, value in enumerate(values.split()[:features]):
                if value != "NaN":  # a missing value is simply not stored
                    row[f"sensor_{i:03d}"] = float(value)
            for test, number_value in row.items():
                yield Measurement(
                    source=SOURCE,
                    lot=LOT,
                    wafer=time.strftime("day %Y-%m-%d"),
                    part=f"U{number:04d}",
                    x=None,
                    y=None,
                    test=test,
                    value=number_value,
                    unit="",
                    lower_limit=None,
                    upper_limit=0.5 if test == "final_result" else None,
                    tested_at=time.isoformat(),
                )
