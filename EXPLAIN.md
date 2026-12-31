# EXPLAIN: how this project works

Notes for Ori. Read this next to the code. Every part is small enough to explain in a few sentences.

## The idea in 30 seconds

A wafer holds many chips, called dies. A test machine measures each die: voltage, resistance, leakage and so on. Each measurement has limits. This tool stores the measurements in a database and answers four questions:

1. How many dies are good? (yield)
2. Which test causes the failures? (failing tests)
3. Is the process safely inside its limits? (Cpk)
4. Is something strange going on, even if the dies still pass? (outliers, clusters, drift)

The data is made up, because real wafer data with positions and limits is rarely public. The benefit is that I know exactly which faults I put in, so I can measure how many the tool finds.

## The path of the data

```
generate.py --> CSV --> load.py --> SQLite --> analysis.py --> cli.py (text report)
                                          \--> detect.py  --> dashboard.py (web page)
generate.py --> true faults --------------------> evaluate.py --> results/
```

## File by file

### `schema.sql`: the database

- Four tables: `wafers`, `tests`, `dies`, `measurements`. Names are stored once and referred to by a number. This is called normalization. It saves space and avoids two spellings of the same test.
- `PRIMARY KEY (die_id, test_id)` means one value per die and test. The database itself prevents duplicates.
- Two views, `results` and `die_results`. A view is a saved query. The pass/fail rule is written only there, so every report uses the same rule.
- Why SQLite: it is a single file, needs no server and comes with Python. A shared production system would use something like PostgreSQL.

### `load.py`: import

- Each CSV row is checked: missing fields, text instead of numbers, `nan`, limits in the wrong order, and limits that differ from the stored ones.
- A bad row is skipped and reported with its line number. The good rows are still loaded.
- If a die is tested twice, the newest value wins. This is done with `ON CONFLICT ... DO UPDATE`. It also means that loading a file twice changes nothing.
- All rows are saved in one transaction, which is fast and avoids half-loaded files.
- `?` placeholders keep data separate from SQL. This prevents SQL injection.

### `generate.py`: made-up data

- Every value starts as a z score: how many standard deviations it is from normal. Faults are added to the z score, then it is converted to volts, ohms and so on.
- Normal disturbances are included on purpose: wafers differ a little, and the wafer edge differs from the centre. Without them, detection would look better than it is.
- `gate_leakage` is skewed (log-normal): it has a long tail to the right. Leakage currents often look like this.
- Three injected faults: an outlier (one die), a cluster (a round group of dies) and drift (a test moves slowly from wafer to wafer).
- The seed makes the data repeatable.

### `analysis.py`: the reports

- Plain SQL with `GROUP BY` for yield and failures.
- "Only failure" counts dies that failed just one test. They show how much yield you would win by fixing that test.
- Cpk = distance from the mean to the nearest limit, divided by 3 sigma. Cpk 1 means the limit is 3 sigma away. 1.33 (4 sigma) is a common target.
- Cpk uses the spread inside wafers. Ppk uses the spread of the whole lot. If Ppk is clearly lower than Cpk, the wafers differ from each other, for example because of drift.
- The window function `AVG(value) OVER (PARTITION BY test_id, wafer_id)` puts the wafer mean next to each value without losing rows.

### `detect.py`: the three detectors

**Outliers.** Compare each die with the median of its own wafer. The distance is measured in "robust sigmas": (q3 - q1) / 1.349. For a bell curve this equals the standard deviation. Median and quartiles are used because one extreme die would pull the mean and make the normal standard deviation larger, and so hide itself.

**Clusters.** Keep dies with a score above 1.5. Join this list with itself to count the neighbours that are unusual in the same direction. A die with at least 4 such neighbours is a cluster die, and at least 4 cluster dies make a report. One weak die means nothing, but many weak dies side by side are very unlikely by chance.

**Drift.** Take the mean of each wafer in time order and fit a straight line. Divide the slope by its standard error to get t. A large t means that the slope is large compared with the normal wafer-to-wafer noise.

### `evaluate.py`: is it any good?

- Settings were chosen on seeds 0-19. The results come from seeds 100-159, which were not used for tuning. This is the same idea as a training set and a test set.
- Seeds 200-219 have no faults, so every report there is a false alarm.
- Precision: how many reports are real? Recall: how many real faults are found? F1 combines both and was used to choose the settings.
- The Wilson interval shows how uncertain a percentage is when there are few cases.

### `secom.py`: a check with real data

SECOM is a public dataset from a real chip factory. It has no positions and no limits, so the wafer map and Cpk do not work. It does show that the import, the SQL and the yield work on data I did not create: the tool counts the same 104 failures that the dataset's own description gives.

### `cli.py` and `dashboard.py`

Both only show results. They contain no calculations of their own, so the text report and the page cannot disagree. Results are cached, so the lot is not analyzed again on every click.
