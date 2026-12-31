# Fault detection results

Made-up data: 60 lots with injected faults and 20 lots without faults. None were used for tuning.
Created with `chiptest evaluate`. Brackets show the 95% confidence interval.

| Fault | Injected | Found | False alarms | Precision | Recall | False alarms per clean lot |
|---|---|---|---|---|---|---|
| outlier | 938 | 604 | 184 | 77% (74% to 80%) | 64% (61% to 67%) | 3.45 |
| cluster | 232 | 146 | 15 | 91% (85% to 94%) | 63% (57% to 69%) | 0.15 |
| drift | 58 | 55 | 2 | 96% (88% to 99%) | 95% (86% to 98%) | 0.05 |

## Recall by fault size

Size is in standard deviations of the test.

| Fault | Size | Found | Injected | Recall |
|---|---|---|---|---|
| outlier | 4-5 | 29 | 169 | 17% |
| outlier | 5-6 | 49 | 148 | 33% |
| outlier | 6-8 | 228 | 293 | 78% |
| outlier | 8-10 | 298 | 328 | 91% |
| cluster | 1.5-2 | 9 | 51 | 18% |
| cluster | 2-2.5 | 26 | 50 | 52% |
| cluster | 2.5-3 | 30 | 40 | 75% |
| cluster | 3-4 | 81 | 91 | 89% |
| drift | 0.3-0.6 | 5 | 8 | 62% |
| drift | 0.6-1 | 8 | 8 | 100% |
| drift | 1-2 | 21 | 21 | 100% |
| drift | 2-3 | 21 | 21 | 100% |

## False alarms by test

| Fault | Test | False alarms |
|---|---|---|
| outlier | gate_leakage | 184 |
| cluster | gate_leakage | 7 |
| cluster | switching_time | 3 |
| cluster | supply_current | 3 |
| cluster | threshold_voltage | 1 |
| cluster | on_resistance | 1 |
| drift | switching_time | 2 |
